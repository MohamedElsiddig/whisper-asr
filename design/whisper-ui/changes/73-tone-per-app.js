/**
 * #73 Tone per app (P8.1 item 2) — DESIGN PROTOTYPE, injected into the running console for review captures.
 * Not production code: the build agent implements the approved changes in React (see mockups/p73-tone-per-app.md).
 *
 * window.__S73 = {
 *   chg:   "A"        73-1 option A — a "Tone per app" tile + section in System → Text & documents (Wording group)
 *        · "B"        73-1 option B — a "Tone per app" row in System → Dictation that opens the same editor in the card
 *        · "rules"    73-2 — the editor in use on A: 3 rules, Chat's tone being changed, recent apps, Try
 *        · "state"    73-2 states sheet on A: state = loading | error | saving | saved | dup | norecent | elsewhere
 *        · "cleanrow" 73-3 — the Dictation card's Clean up row for Style = Per app
 *        · "entries"  73-4 — the applied tone on Dictation page entries (needs the [sample] takes of tools/p73-review.cjs)
 *   state, expand: see above
 * }
 * Sets window.__S73_APPLIED = true when done. Classes are prefixed `p73-`, except the app's own (.card, .ch, .kv, .btn,
 * .sel, .schip, .pill, .sempty, .serr, .skel, .hint, .sysd-*) which are reused on purpose.
 */
(function () {
  const S = window.__S73 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"/></svg>`;
  const TONES = ["light", "standard", "formal", "casual", "plain", "off"];
  const W = { light: "Light", standard: "Standard", formal: "Formal", casual: "Casual", plain: "Plain", off: "Off", default: "Default" };
  const tag = (t, extra = "") => `<span class="p73-tone ${t}${extra}">${W[t]}</span>`;
  const sel = (id, v, { def = false, label = "", noOff = false } = {}) =>
    `<select class="sel p73-sel" id="${id}" aria-label="${esc(label)}">${def ? `<option value="default"${v === "default" ? " selected" : ""}>Default (Light)</option>` : ""}${TONES.filter((t) => !(noOff && t === "off")).map((t) => `<option${t === v ? " selected" : ""}>${W[t]}</option>`).join("")}</select>`;

  const CSS = `
  .p73-ed { font-size: 12.5px; }
  .p73-ed .kv { grid-template-columns: 150px minmax(0, 1fr); }
  .p73-ed .kv dd.block { padding-top: 9px; padding-bottom: 11px; }
  .p73-in { max-width: 1120px; }
  .p73-sub { color: var(--muted); font-size: 12px; }
  .p73-tone { display: inline-flex; align-items: center; height: 22px; padding: 0 9px; border-radius: var(--r-pill); background: var(--inset); border: 1px solid var(--border); font-size: 12px; font-weight: 600; color: var(--text-2); white-space: nowrap; }
  .p73-tone.off { background: none; border-style: dashed; color: var(--muted); }
  .p73-tone.chg { border-color: var(--primary-soft-border); background: var(--primary-soft); color: var(--primary); }
  .p73-tbl { display: grid; grid-template-columns: minmax(0, 1fr) 150px 92px; border: 1px solid var(--border); border-radius: var(--r-ctl); overflow: hidden; }
  .p73-tbl > div { display: contents; }
  .p73-tbl > div > * { padding: 8px 11px; border-bottom: 1px solid var(--row); display: flex; align-items: center; gap: 8px; min-width: 0; }
  .p73-tbl > div:last-child > * { border-bottom: 0; }
  .p73-tbl .th > * { background: var(--inset); color: var(--muted); font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; padding-top: 6px; padding-bottom: 6px; }
  .p73-tbl .nm { flex-direction: column; align-items: flex-start; gap: 1px; }
  .p73-tbl .nm b { font-weight: 600; color: var(--text); }
  .p73-tbl .nm small { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .p73-tbl .nm code, .p73-id { font: 11.5px var(--mono); font-feature-settings: normal; color: var(--muted); }
  .p73-tbl .ac { justify-content: flex-end; }
  .p73-tbl .sel { width: 100%; }
  .p73-tbl .was { font-size: 11.5px; color: var(--muted); }
  .p73-rules { grid-template-columns: minmax(0, 1fr) 150px 44px; }
  .p73-rec { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 110px; }
  .p73-add { display: flex; gap: 8px; align-items: center; margin-top: 8px; flex-wrap: wrap; }
  .p73-add input, .p73-try input { height: 30px; padding: 0 10px; border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; min-width: 0; }
  .p73-add input { flex: 1 1 300px; max-width: 420px; }
  .p73-add .sel { width: 130px; }
  .p73-try { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .p73-try input { width: 260px; }
  .p73-res { display: inline-flex; align-items: center; gap: 8px; }
  .p73-empty { padding: 12px; border: 1px dashed var(--border-strong); border-radius: var(--r-ctl); color: var(--muted); font-size: 12.5px; }
  .p73-empty b { color: var(--text-2); }
  .p73-ed .hint { border-top: 1px solid var(--border); display: flex; gap: 10px; flex-wrap: wrap; align-items: baseline; }
  .p73-ed .hint details summary { color: var(--primary); cursor: pointer; font-weight: 600; }
  .p73-ed .hint details[open] { flex-basis: 100%; }
  .p73-how { margin: 8px 0 0; display: grid; grid-template-columns: 90px minmax(0, 1fr); gap: 4px 12px; max-width: 900px; }
  .p73-how dt { font-weight: 600; color: var(--text-2); }
  .p73-how dd { margin: 0; }
  .p73-bar { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  .p73-bar .msg { font-size: 12px; color: var(--muted); white-space: nowrap; }
  .p73-bar .msg.ok { color: var(--green-ink); font-weight: 600; }
  .p73-err { color: var(--red); font-size: 12px; flex-basis: 100%; }
  .p73-note { display: flex; align-items: center; gap: 10px; padding: 8px 13px; background: var(--amber-soft); color: var(--text-2); border-bottom: 1px solid var(--border); font-size: 12px; }
  .p73-note .btn { margin-left: auto; }
  /* B: the editor opens inside the Dictation card, under its row */
  .p73-span { grid-column: 1 / -1; margin: 0; padding: 0 13px 13px; border-bottom: 1px solid var(--row); }
  .p73-panel { border: 1px solid var(--primary-soft-border); border-radius: var(--r-card); background: var(--surface); }
  .p73-panel > .ch { background: var(--primary-soft); border-radius: var(--r-card) var(--r-card) 0 0; }
  .p73-tsum { display: inline-flex; flex-wrap: wrap; gap: 4px 12px; color: var(--muted); }
  .p73-tsum b { color: var(--text-2); font-weight: 600; }
  /* 73-4: the tone on a dictation's clean-up step */
  .dk-st .p73-tw { color: var(--text-2); font-weight: 600; }
  .dk-st .p73-src { color: var(--muted); }
  .dk-meta > .p73-mt { display: none; color: var(--text-2); font-weight: 600; }
  .dk-st .p73-dash { width: 13px; text-align: center; color: var(--muted); font-weight: 700; }
  @media (max-width: 700px) {
    .dk-meta > .p73-mt { display: inline; }
    .p73-ed .sel, .p73-try input { height: 44px; }
    .p73-ed .kv { grid-template-columns: minmax(0, 1fr); }
    .p73-ed .kv dt { border-bottom: 0; padding-bottom: 2px; }
    .p73-tbl, .p73-rules, .p73-rec { grid-template-columns: minmax(0, 1fr) auto; }
    .p73-tbl .th { display: none; }
    .p73-tbl > div > * { border-bottom: 0; padding: 6px 11px; }
    .p73-tbl > div > .nm { grid-column: 1 / -1; padding-top: 10px; }
    .p73-tbl > div:not(:last-child) > :last-child { border-bottom: 1px solid var(--row); }
    .p73-tbl > div:not(:last-child) > :nth-last-child(2) { border-bottom: 1px solid var(--row); }
    .p73-tbl .nm small { white-space: normal; }
    .p73-tbl .sel, .p73-add .sel { height: 44px; }
    .p73-tbl .btn, .p73-add .btn, .p73-try .btn { height: 44px; }
    .p73-tbl .iconbtn { width: 44px; height: 44px; }
    .p73-add input, .p73-try input { height: 44px; flex: 1 1 100%; max-width: none; width: 100%; }
    .p73-add .sel { flex: 1 1 auto; }
    .p73-bar .msg { display: none; }
    .p73-span { padding: 0 0 13px; }
    .p73-how { grid-template-columns: minmax(0, 1fr); }
    .p73-how dd { margin-bottom: 6px; }
  }`;

  // ---------------------------------------------------------------- [sample] content of the editor
  const CATS = [
    { k: "email", n: "Email", t: "formal", apps: "Mail, Outlook, Spark, Thunderbird · sites Gmail, Outlook" },
    { k: "chat", n: "Chat", t: "casual", apps: "Slack, Messages, WhatsApp, Teams, Telegram, Discord, Signal · sites Slack, WhatsApp, Teams, Discord" },
    { k: "code", n: "Code & terminals", t: "plain", apps: "Xcode, VS Code, Cursor, Zed, Sublime Text, JetBrains IDEs, Terminal, iTerm2, Warp, Ghostty, kitty, Alacritty" },
    { k: "browser", n: "Browsers", t: "default", apps: "Safari, Chrome, Firefox, Arc, Edge, Brave · a known site follows its category, other sites the default" },
  ];
  const RULES = [
    { n: "Notes", id: "com.apple.Notes", t: "standard" },
    { n: "1Password", id: "com.1password.1password", t: "off" },
    { n: "WhatsApp (site)", id: "site:whatsapp", t: "light" },
  ];
  // apps of the last 90 days' dictations ([sample]); `rule` = already has one of the owner's rules
  const SEEN = [
    { n: "Mail", id: "com.apple.mail", c: 23, gets: "formal", why: "Email (built-in)" },
    { n: "Slack", id: "com.tinyspeck.slackmacgap", c: 17, gets: "casual", why: "Chat (built-in)" },
    { n: "Notes", id: "com.apple.Notes", c: 9, gets: "light", why: "default", rule: "standard" },
    { n: "Google Chrome · Gmail", id: "site:gmail", c: 6, gets: "formal", why: "Email (built-in site)" },
    { n: "Terminal", id: "com.apple.Terminal", c: 5, gets: "plain", why: "Code & terminals (built-in)" },
    { n: "1Password", id: "com.1password.1password", c: 2, gets: "light", why: "default", rule: "off" },
    { n: "Pages", id: "com.apple.iWork.Pages", c: 2, gets: "light", why: "default" },
  ];

  function catTable(chg) {
    const rows = CATS.map((c) => {
      const open = chg === c.k;
      const tone = c.t === "default" ? `<span class="p73-tone">Default (Light)</span>` : tag(c.t);
      return `<div><span class="nm"><b>${c.n}</b><small title="${esc(c.apps)}">${esc(c.apps)}</small></span>
        <span>${open ? sel(`p73-cat-${c.k}`, "standard", { def: true, label: `${c.n} tone` }) : tone}</span>
        <span class="ac">${open ? `<button type="button" class="btn sm ghost">Reset</button>` : `<button type="button" class="btn sm" aria-label="Change the ${c.n} tone">Change</button>`}</span></div>`;
    }).join("");
    return `<div class="p73-tbl" role="table" aria-label="Built-in categories"><div class="th"><span>Category · apps</span><span>Tone</span><span></span></div>${rows}</div>
      ${chg ? `<div class="p73-sub" style="margin-top:6px">Chat: <b>was Casual</b> · not saved yet</div>` : ""}`;
  }

  function rulesBlock(rules, { dup = false } = {}) {
    const add = `<div class="p73-add"><input aria-label="App id or site" placeholder="App id (com.apple.Notes) or site:gmail"${dup ? ' value="com.apple.Notes" aria-invalid="true"' : ""}>${sel("p73-add-t", "standard", { def: true, label: "Tone for the new rule" })}<button type="button" class="btn sm">${ic("check")}Add rule</button>
      ${dup ? `<span class="p73-err" role="alert">Notes already has a rule (Standard) — change it in the list.</span>` : ""}</div>`;
    if (!rules.length)
      return `<div class="p73-empty"><b>No rules yet.</b> The built-in categories and the default tone cover every app. Add one from <b>Recent apps</b> below, or type an app id.</div>${add}`;
    const rows = rules.map((r) => `<div><span class="nm"><b>${esc(r.n)}</b><code>${esc(r.id)}</code></span><span>${sel(`p73-r-${r.id}`, r.t, { def: true, label: `${r.n} tone` })}</span>
      <span class="ac"><button type="button" class="iconbtn" aria-label="Remove the rule for ${esc(r.n)}">${ic("x")}</button></span></div>`).join("");
    return `<div class="p73-tbl p73-rules" role="table" aria-label="Your rules"><div class="th"><span>App or site</span><span>Tone</span><span></span></div>${rows}</div>${add}`;
  }

  function recentBlock(rules, empty) {
    if (empty) return `<div class="p73-empty">No dictations in the last 90 days. Apps appear here after you dictate into them (with <b>Keep dictation history</b> on).</div>`;
    const ruled = new Map(rules.map((r) => [r.id, r]));
    const rows = SEEN.map((s) => {
      const r = ruled.get(s.id);
      const gets = r ? `${tag(r.t)}<span class="p73-sub">your rule</span>` : `${tag(s.gets)}<span class="p73-sub">${s.why}</span>`;
      return `<div><span class="nm"><b>${esc(s.n)}</b><small>${s.c} takes · <code>${esc(s.id)}</code></small></span><span>${gets}</span>
        <span class="ac">${r ? `<span class="p73-sub">Has a rule</span>` : `<button type="button" class="btn sm" aria-label="Add a rule for ${esc(s.n)}">+ Rule</button>`}</span></div>`;
    }).join("");
    return `<div class="p73-tbl p73-rec" role="table" aria-label="Recent apps"><div class="th"><span>App · takes (90 days)</span><span>Gets today</span><span></span></div>${rows}</div>`;
  }

  const tryBlock = (q, res, why) => `<div class="p73-try"><input aria-label="App or site to try" value="${esc(q)}" list="p73-seen"><span class="p73-res" role="status">→ ${tag(res)}<span class="p73-sub">${esc(why)}</span></span></div>`;

  const HOW = `<details><summary>How tones work</summary><dl class="p73-how">
      <dt>Light</dt><dd>Punctuation and capitals; removes um, uh and stutters. No rewording. Today's style.</dd>
      <dt>Standard</dt><dd>Light, plus false starts, repeats and “no, I mean…” fixes.</dd>
      <dt>Formal</dt><dd>Standard, plus complete, polished sentences. Never adds a greeting or sign-off. Arabic keeps your dialect.</dd>
      <dt>Casual</dt><dd>Keeps contractions and your phrasing; no full stop after a one-line message.</dd>
      <dt>Plain</dt><dd>Removes um, uh and repeated words only. No text model, instant — for code and terminals.</dd>
      <dt>Off</dt><dd>Pasted as spoken for this app.</dd>
      <dt>Order</dt><dd>your rule → built-in site or app category → default tone. Code, paths, URLs and e-mail addresses are never changed in any tone.</dd>
    </dl></details>`;

  /** The section's body. kind: fresh (73-1) · rules (73-2) · saving · saved · dup · norecent · elsewhere */
  function body(kind) {
    const rules = kind === "fresh" ? [] : RULES;
    const chg = kind === "rules" || kind === "saving" ? "chat" : null;
    const tryRes = kind === "fresh" ? ["Slack", "casual", "Chat (built-in)"] : ["site:gmail", "formal", "Email (built-in site Gmail)"];
    return `${kind === "elsewhere" ? `<div class="p73-note" role="status">${ic("alert")}Changed elsewhere — someone saved Tone per app in another tab. Your edits are kept.<button type="button" class="btn sm">Reload</button></div>` : ""}
      <div class="p73-ed"><dl class="kv">
      <dt><label for="p73-def">Default tone</label></dt><dd>${sel("p73-def", "light", { noOff: true, label: "Default tone" })}<span class="sub">apps with no rule and no category · Light is today's style</span></dd>
      <dt>Built-in</dt><dd class="block"><div class="p73-in">${catTable(chg)}</div></dd>
      <dt>Your rules</dt><dd class="block"><div class="p73-in">${rulesBlock(rules, { dup: kind === "dup" })}</div></dd>
      <dt>Recent apps</dt><dd class="block"><div class="p73-in">${recentBlock(rules, kind === "norecent")}</div></dd>
      <dt><label>Try an app</label></dt><dd>${tryBlock(...tryRes)}</dd>
    </dl>
    <div class="hint">Applies when Whisper Dictate's Style is <b>Per app</b> (Settings → Clean up), on the Mac and Linux. A rule never turns clean-up on. ${HOW}</div></div>`;
  }

  function headerBar(kind) {
    if (kind === "rules") return `<span class="p73-bar"><span class="msg">1 unsaved change</span><button type="button" class="btn sm ghost">Cancel</button><button type="button" class="btn sm primary">Save</button></span>`;
    if (kind === "saving") return `<span class="p73-bar"><span class="msg">Saving…</span><button type="button" class="btn sm primary" disabled>Saving…</button></span>`;
    if (kind === "saved") return `<span class="p73-bar"><span class="msg ok" role="status">✓ Saved</span><button type="button" class="btn sm primary" disabled>Save</button></span>`;
    return `<span class="p73-bar"><button type="button" class="btn sm primary" disabled title="No changes">Save</button></span>`;
  }

  function card(kind, id = "p73-card") {
    const head = `<div class="ch"><h2 id="h-${id}">Tone per app</h2><span class="note left">how dictation clean-up sounds in each app</span>${headerBar(kind)}</div>`;
    let inner;
    if (kind === "loading") inner = `<div class="sload" aria-busy="true"><div class="skg"><div class="skel skh" style="width:22%"></div>${[0, 1, 2, 3, 4].map(() => `<div class="skrow"><span class="skel"></span><span class="skel"></span></div>`).join("")}</div></div><span class="sr">Loading…</span>`;
    else if (kind === "error") inner = `<div class="serr" role="alert">${ic("alert")}Couldn't load Tone per app: the app didn't answer (502).<button type="button" class="btn sm">Try again</button></div>`;
    else inner = body(kind);
    return `<section class="card p73" id="${id}" aria-labelledby="h-${id}">${head}${inner}</section>`;
  }

  // ---------------------------------------------------------------- 73-1 A / 73-2: System → Text & documents
  function placeA(kind) {
    const panel = $("#stpanel-text");
    const nav = $(".sysd-nav", panel);
    const tm = $$(".sysd-t", nav).find((t) => /Text model/.test(t.textContent));
    const rules = kind === "fresh" ? 0 : 3;
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "sysd-t";
    tile.setAttribute("aria-current", "true");
    tile.innerHTML = `<b><span class="sysd-tn">Tone per app</span>${kind === "loading" ? `<span class="skel sysd-sk" aria-hidden="true"></span>` : kind === "error" ? `<span class="schip bad">Couldn't load</span>` : rules ? `<span class="schip ok">${rules} rules</span>` : `<span class="schip off">No rules</span>`}</b><small>${kind === "loading" || kind === "error" ? " " : "email Formal · chat Casual · code Plain · others Light"}</small>`;
    $$(".sysd-t", nav).forEach((t) => t.removeAttribute("aria-current"));
    tm.after(tile);
    $$(".sysd-sec", panel).forEach((s) => (s.hidden = true));
    const sec = document.createElement("div");
    sec.className = "sysd-sec";
    sec.id = "sysd-tone-per-app";
    sec.innerHTML = card(kind);
    $(".sysd-main", panel).appendChild(sec);
    // the crumb names the open section (#71-2)
    $$("header *, .top *").forEach((e) => { if (e.childNodes.length === 1 && e.firstChild.nodeType === 3 && /Text & documents · Text model/.test(e.textContent)) e.textContent = e.textContent.replace("Text model", "Tone per app"); });
  }

  // ---------------------------------------------------------------- 73-1 B: a row in System → Dictation + the editor in the card
  function placeB() {
    const kv = $("#dict-card dl.kv");
    const dt = $$("dt", kv).find((d) => d.textContent.trim() === "Clean up");
    const dd = dt.nextElementSibling;
    const t = document.createElement("template");
    t.innerHTML = `<dt id="p73-row-l">Tone per app</dt>
      <dd><span class="p73-tsum"><span>email <b>Formal</b></span><span>chat <b>Casual</b></span><span>code <b>Plain</b></span><span>others <b>Light</b></span><span>no rules</span></span><button type="button" class="btn sm" aria-expanded="true" aria-controls="p73-bcard">Edit…</button></dd>
      <div class="p73-span"><div class="p73-panel">${card("fresh", "p73-bcard").replace('class="card p73"', 'class="p73"')}</div></div>`;
    dd.after(t.content);
  }

  // ---------------------------------------------------------------- 73-3: the Clean up row for Style = Per app
  function cleanRow() {
    const kv = $("#dict-card dl.kv");
    const dt = $$("dt", kv).find((d) => d.textContent.trim() === "Clean up");
    const dd = dt.nextElementSibling;
    const pill = $(".pill", dd);
    const spark = pill ? $("svg", pill)?.outerHTML ?? "" : "";
    dd.innerHTML = `<span class="pill ok">${spark}On · Per app</span><span class="sub">sample-7b-instruct · 3 rules · others Light · as spoken after 15 s</span><a class="link p58cl" href="#/system?tab=text&amp;sec=tone-per-app">Tone per app</a>`;
  }

  // ---------------------------------------------------------------- 73-4: the applied tone on Dictation entries
  /** text start → [tone, where, source (details only), seconds] — [sample] */
  const ENTRY = S.tones || {};
  function entries() {
    for (const li of $$(".dk-it")) {
      const txt = $(".dk-txt", li)?.textContent || "";
      const key = Object.keys(ENTRY).find((k) => txt.startsWith(k));
      if (!key) continue;
      const e = ENTRY[key];
      // phone: the step strip is hidden on a row (#72), so the tone word joins the meta line after the app
      const meta = $(".dk-meta", li);
      if (meta && !$(".p73-mt", meta)) {
        const m = document.createElement("span");
        m.className = "p73-mt";
        m.textContent = e.tone;
        meta.firstElementChild ? meta.firstElementChild.after(m) : meta.appendChild(m);
      }
      for (const st of $$(".dk-st", li)) {
        const word = $("b", st)?.textContent || "";
        const long = st.closest(".dk-steps.long");
        if (!/^Cleaned up|^Kept as spoken|^Translated/.test(word)) continue;
        if (/^Translated/.test(word) && !e.translate) continue;
        if (/^(Cleaned|Kept)/.test(word) && e.translate) continue;
        const span = $("span", st) || st.appendChild(document.createElement("span"));
        const head = `<span class="p73-tw">${e.tone}</span>${e.where ? ` · ${esc(e.where)}` : ""}`;
        span.innerHTML = long ? `${head} <span class="p73-src">— ${esc(e.src)}${e.extra ? ` · ${esc(e.extra)}` : ""}</span>` : head;
        if (e.off) {
          st.classList.add("p73-off");
          $("b", st).textContent = "Not cleaned";
          const svg = $("svg", st);
          if (svg) svg.outerHTML = `<span class="p73-dash" aria-hidden="true">–</span>`;
        }
      }
    }
  }

  const st = document.createElement("style");
  st.id = "p73-css";
  st.textContent = CSS;
  document.head.appendChild(st);
  try {
    if (S.chg === "A") placeA("fresh");
    else if (S.chg === "B") placeB();
    else if (S.chg === "rules") placeA("rules");
    else if (S.chg === "state") placeA(S.state);
    else if (S.chg === "cleanrow") cleanRow();
    else if (S.chg === "entries") entries();
  } catch (e) {
    console.log("p73 inject failed: " + e.message);
  }
  window.__S73_APPLIED = true;
})();
