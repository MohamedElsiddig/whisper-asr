/**
 * #75 Assistant key (P8.1 item 4) — DESIGN PROTOTYPE, injected into the running console for review captures.
 * Not production code: the build agent implements the approved changes in React (see mockups/p75-assistant.md).
 *
 * window.__S75 = {
 *   chg:   "A" | "B" | "C"   75-1 — how an assistant entry shows on the Dictation page (A answer-first · B command-first ·
 *                            C chat pair). Needs `data` = the [sample] takes (tools/p75-sample.cjs).
 *        · "filter"         75-1 — the Mode filter gains Assistant (drawn on A, Mode = Assistant picked, list open)
 *        · "state"          75-1 states on A (state = again | running | confirm | refused | nochoice | cloud | nomodel | empty)
 *        · "row"            75-2 — the Dictation card's fourth shortcut row "Ask assistant ⌃⌥A"
 *        · "setA" | "setB" | "setC"   75-3 — where the Assistant settings live (A tile in Machines & models · B a row +
 *                            panel in the Dictation card · C a tile in Text & documents)
 *        · "set"            75-3 states on A (state = local | cloud | off | nomodel | voice)
 *   data:  the Dictation entries the page was given (to find the assistant rows and draw them)
 *   open:  the id of the entry drawn open
 * }
 * Sets window.__S75_APPLIED = true when done. Classes are prefixed `p75-`, except the app's own (.dk-*, .kv, .btn,
 * .schip, .pill, .rowhint, .sempty, .sel, .lswitch, .tmwarn, .sysd-*) which are reused on purpose.
 */
(function () {
  const S = window.__S75 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"/></svg>`;
  // new sprite symbol `i-ask` (24-grid, 2 px stroke like the rest of the sprite): a speech bubble with a question mark
  const ASK_PATH = `<path d="M5 4.5h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-6.5L8 21v-3.5H5a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M9.8 9.3a2.2 2.2 0 1 1 3.1 2c-.6.3-.9.7-.9 1.4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="15.3" r="1.1" fill="currentColor"/>`;
  const ask = (cls = "") => `<svg class="i p75-ask ${cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${ASK_PATH}</svg>`;
  const cloudI = `<svg class="i p75-cl" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.6A3.3 3.3 0 0 0 7 18.5Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>`;
  const rtl = (t) => /[؀-ۿ]/.test(t || "");
  const dir = (t) => (rtl(t) ? ' dir="rtl"' : "");
  const cut = (t, n) => (t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t);
  const flat = (t) => String(t || "").replace(/\n+/g, " ");

  const CSS = `
  :root { --ask: #0f766e; --ask-soft: #e7f6f3; --ask-border: #9fd6cd; }
  [data-theme=dark] { --ask: #2dd4bf; --ask-soft: #0d2421; --ask-border: #1d4c46; }
  .p75-ask { width: 14px; height: 14px; flex: none; color: var(--ask); }
  .p75-cl { width: 14px; height: 14px; flex: none; }
  .dk-meta > .p75-cmd { color: var(--text-2); font-weight: 600; display: inline-flex; align-items: center; gap: 5px; }
  .dk-meta > .p75-cloud { display: inline-flex; align-items: center; gap: 4px; color: var(--amber); font-weight: 600; }
  .dk-txt.p75-q { font-weight: 600; display: block; }
  .dk-txt.p75-q .p75-ask { width: 15px; height: 15px; margin-right: 6px; vertical-align: -2px; }
  .p75-prev { font-size: 12.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .p75-prev b { font-weight: 600; color: var(--text-2); }
  .p75-chat { display: grid; gap: 6px; min-width: 0; }
  .p75-bub { max-width: 82%; padding: 7px 11px; border-radius: 12px; font-size: 13px; line-height: 1.45; text-align: left; border: 1px solid var(--border); }
  .p75-bub.me { justify-self: end; background: var(--inset); border-bottom-right-radius: 4px; font-weight: 600; color: var(--text-2); display: inline-flex; gap: 6px; align-items: center; }
  .p75-bub.ans { justify-self: start; background: var(--ask-soft); border-color: var(--ask-border); border-bottom-left-radius: 4px; color: var(--text); white-space: pre-line; cursor: pointer; }
  .p75-bub.ans .cl { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .p75-bub.ans.none { background: var(--inset); color: var(--muted); font-style: italic; border-color: var(--border); }
  .p75-ans { white-space: pre-line; line-height: 1.55; }
  .p75-tag { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; margin-left: 8px; border-radius: 999px; background: var(--ask-soft); border: 1px solid var(--ask-border); font-size: 11.5px; font-weight: 600; color: var(--ask); white-space: nowrap; vertical-align: 1px; }
  .p75-src { display: flex; flex-wrap: wrap; gap: 6px; }
  .p75-src a { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px; border-radius: var(--r-ctl); border: 1px solid var(--border-strong); background: var(--surface); font-size: 12.5px; color: var(--primary); text-decoration: none; font-weight: 600; }
  .p75-src a small { color: var(--muted); font-weight: 500; }
  .p75-src a .n { color: var(--muted); font-weight: 600; }
  .p75-cnote { display: flex; gap: 7px; align-items: flex-start; margin-top: 8px; font-size: 12px; color: var(--text-2); padding: 7px 10px; border-radius: var(--r-ctl); background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 34%, var(--border)); }
  .p75-cnote .p75-cl { color: var(--amber); margin-top: 1px; }
  .dk-st.p75-cs svg { color: var(--amber); }
  .p75-rr { display: flex; gap: 10px 14px; align-items: center; flex-wrap: wrap; padding: 12px 13px; border-top: 1px solid var(--row); }
  .p75-rr label { display: inline-flex; align-items: center; gap: 8px; font-size: 12.5px; font-weight: 600; flex: 1 1 360px; max-width: 560px; }
  .p75-rr input { flex: 1; height: 30px; padding: 0 10px; border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; min-width: 0; color: var(--text); }
  .p75-rr .dk-note { flex: 1 1 260px; font-size: 12px; color: var(--muted); }
  .p75-rr .cb { display: flex; gap: 8px; margin-left: auto; }
  .p75-conf { display: flex; gap: 10px 14px; align-items: center; flex-wrap: wrap; padding: 12px 13px; border-top: 1px solid var(--row); background: var(--amber-soft); }
  .p75-conf p { margin: 0; flex: 1 1 360px; font-size: 12.5px; color: var(--text-2); }
  .p75-conf p b { color: var(--text); }
  .p75-conf .cb { display: flex; gap: 8px; margin-left: auto; }
  .p75-prog { display: flex; align-items: center; gap: 10px; font-size: 12.5px; color: var(--text-2); }
  .p75-prog .bar { width: 160px; height: 6px; border-radius: 3px; background: var(--inset); border: 1px solid var(--border); overflow: hidden; }
  .p75-prog .bar i { display: block; height: 100%; width: 50%; background: var(--ask); }
  .p75-lb { position: absolute; z-index: 50; min-width: 200px; padding: 4px; border-radius: 8px; background: var(--surface); border: 1px solid var(--border-strong); box-shadow: 0 10px 30px rgba(0,0,0,.18); font-size: 13px; }
  .p75-lb div { height: 28px; display: flex; align-items: center; gap: 8px; padding: 0 10px 0 26px; border-radius: 5px; position: relative; color: var(--text); }
  .p75-lb div.on { background: var(--primary); color: #fff; }
  .p75-lb div.on::before { content: "✓"; position: absolute; left: 9px; }
  .p75-lb small { margin-left: auto; color: inherit; opacity: .7; font-size: 11.5px; }
  /* 75-3 settings */
  .p75-set .kv dd { flex-wrap: wrap; }
  .p75-bar { display: inline-flex; align-items: center; gap: 8px; margin-left: auto; }
  .p75-bar .msg { font-size: 12px; color: var(--muted); }
  .p75-num { width: 64px; height: 30px; padding: 0 8px; border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); color: var(--text); font-size: 13px; text-align: right; }
  .p75-cmds { width: 100%; max-width: 980px; border-collapse: collapse; font-size: 12.5px; margin-top: 4px; }
  .p75-cmds th { text-align: left; font-weight: 600; color: var(--muted); font-size: 11.5px; padding: 4px 8px 4px 0; border-bottom: 1px solid var(--row); }
  .p75-cmds td { padding: 5px 8px 5px 0; border-bottom: 1px solid var(--row); color: var(--text-2); vertical-align: top; }
  .p75-cmds td:first-child { font-weight: 600; color: var(--text); white-space: nowrap; }
  .p75-cmds td.ar { font-family: var(--arabic); direction: rtl; text-align: right; }
  .p75-cmds .n { color: var(--muted); font-size: 11.5px; }
  .p75-disc { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 600; color: var(--primary); background: none; border: 0; padding: 0; cursor: pointer; }
  .p75-wrap { flex-basis: 100%; }
  .p75-no { font-size: 12px; color: var(--muted); margin-top: 6px; }
  .lswitch[aria-disabled="true"] { opacity: 1; cursor: not-allowed; }
  .lswitch[aria-disabled="true"] .ltrack { background: var(--inset) !important; border-color: var(--border-strong) !important; }
  .lswitch[aria-disabled="true"] .lstate { color: var(--faint); }
  .p75-span { grid-column: 1 / -1; padding: 4px 0 8px; }
  .p75-panel { border: 1px solid var(--border-strong); border-radius: var(--r-card); background: var(--surface); }
  .p75-panel .ch { border-bottom: 1px solid var(--row); }
  .p75-new { outline: 2px dashed var(--primary); outline-offset: 3px; border-radius: 4px; }
  @media (max-width: 700px) {
    .p75-prev { white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
    .p75-bub { max-width: 92%; }
    .p75-rr .btn, .p75-conf .btn, .p75-src a { min-height: 44px; height: 44px; }
    .p75-rr label { flex-basis: 100%; max-width: none; }
    .p75-rr input, .p75-num { height: 44px; }
    .p75-rr .cb, .p75-conf .cb { width: 100%; }
    .p75-rr .cb .btn, .p75-conf .cb .btn { flex: 1; }
    .p75-prog .bar { width: 100px; }
    .p75-cmds td:nth-child(3), .p75-cmds th:nth-child(3) { display: none; }
  }`;
  const st = document.createElement("style");
  st.id = "p75-css";
  st.textContent = CSS;
  document.head.appendChild(st);

  // ---------------------------------------------------------------- words (spec §3.2)
  const INTENT = { summarise: "Summarise", ask: "Ask", copy_transcript: "Copy transcript", translate_transcript: "Translate", documents: "Documents",
    open: "Open", record: "Record", speak: "Read aloud", status: "Status", help: "Help", none: "Not supported" };
  const CLIENT = { copied: "you copied the answer", opened: "opened in the browser", spoken: "read aloud", dismissed: "", declined: "you said no", confirmed: "you said yes" };
  const appName = (d) => d.app?.name || "";

  function view(d) {
    const s = d.steps || {};
    const a = s.assistant || {};
    const it = INTENT[a.intent] || "Assistant";
    const cloud = a.engine === "cloud";
    const by = cloud ? `${a.provider} · ${a.model}` : a.model;
    let status;
    if (a.status === "running") status = { tone: "busy", word: "Asking", why: S.progress || "summarising part 2 of 4" };
    else if (a.status === "confirm") status = { tone: "busy", word: "Waiting for you", why: "Generate documents? — answer in the Mac app" };
    else if (s.transcribe?.status === "failed") status = { tone: "bad", word: "Failed", why: "no question heard" };
    else if (a.status === "ok") status = { tone: "ok", word: "Answered", why: CLIENT[a.client] || "" };
    else if (a.status === "declined") status = { tone: "warn", word: "Declined", why: "you said no · nothing was sent" };
    else if (a.status === "refused") status = { tone: "warn", word: "Refused", why: "not something the assistant does" };
    else if (a.code === "no_choice") status = { tone: "warn", word: "Not answered", why: "3 recordings matched · none picked" };
    else if (a.code === "no_text_model") status = { tone: "bad", word: "Failed", why: "needs a text model" };
    else status = { tone: "bad", word: "Failed", why: a.code || "" };
    const short = [{ tone: "ok", icon: "check", word: "Heard", detail: "Turbo" }];
    const long = [{ tone: "ok", icon: "check", word: "Heard", detail: `“${d.text.command}” — Turbo · ${s.transcribe?.sec ?? 0.6} s` }];
    if (a.intent && a.intent !== "none") {
      const tgt = a.understood && /“(.+?)”/.exec(a.understood)?.[1];
      short.push({ tone: "ok", icon: "check", word: "Understood", detail: `${it}${tgt && a.intent !== "ask" ? ` · ${tgt}` : ""}` });
      long.push({ tone: "ok", icon: "check", word: "Understood", detail: `${a.understood} — ${a.source === "model" ? "picked by the text model" : "matched a known command"}` });
    }
    if (a.status === "ok") {
      if (a.model) {
        short.push({ tone: "ok", icon: "check", word: "Answered", detail: cloud ? `${a.provider} (cloud)` : a.model, cloud });
        long.push({ tone: "ok", icon: "check", word: "Answered", detail: `${by} · ${cloud ? "cloud" : "local"} · ${a.sec} s`, cloud });
      } else {
        short.push({ tone: "ok", icon: "check", word: "Answered", detail: "no model needed" });
        long.push({ tone: "ok", icon: "check", word: "Answered", detail: `no model needed · ${a.sec} s` });
      }
      if (a.client && CLIENT[a.client]) { short.push({ tone: "ok", icon: "check", word: a.client === "copied" ? "Copied" : a.client === "opened" ? "Opened" : "Read aloud", detail: "" }); long.push({ tone: "ok", icon: "check", word: a.client === "copied" ? "Copied" : a.client === "opened" ? "Opened" : "Read aloud", detail: `${CLIENT[a.client]} — in the Mac app` }); }
    } else if (a.status === "running") {
      short.push({ tone: "busy", icon: "restart", word: "Summarising", detail: "part 2 of 4" });
      long.push({ tone: "busy", icon: "restart", word: "Summarising", detail: `part 2 of 4 — ${by}` });
    } else if (a.status === "confirm") {
      short.push({ tone: "busy", icon: "restart", word: "Waiting", detail: "for your yes or no" });
      long.push({ tone: "busy", icon: "restart", word: "Waiting", detail: "Generate documents with Claude · Anthropic (cloud, paid)? — expires in 2 min" });
    } else if (a.status === "declined") {
      short.push({ tone: "warn", icon: "alert", word: "Declined", detail: "nothing was sent" });
      long.push({ tone: "warn", icon: "alert", word: "Declined", detail: "you said no — nothing was sent to Anthropic" });
    } else if (a.status === "refused") {
      short.push({ tone: "warn", icon: "alert", word: "Refused", detail: "not supported" });
      long.push({ tone: "warn", icon: "alert", word: "Refused", detail: "not something the assistant does — it answers about your recordings, dictations and this app" });
    } else if (a.code === "no_choice") {
      short.push({ tone: "warn", icon: "alert", word: "Not answered", detail: "no recording picked" });
      long.push({ tone: "warn", icon: "alert", word: "Not answered", detail: "3 recordings matched; the question closed before one was picked" });
    } else {
      short.push({ tone: "bad", icon: "x", word: "Not answered", detail: a.code === "no_text_model" ? "no text model" : a.code || "" });
      long.push({ tone: "bad", icon: "x", word: "Not answered", detail: a.code === "no_text_model" ? "needs a text model — set one in Text model" : a.code || "" });
    }
    return { a, it, status, short, long, cloud, by };
  }

  const stepsHTML = (list, isLong) => `<ul class="dk-steps${isLong ? " long" : ""}" aria-label="Steps">${list.map((x) =>
    `<li class="dk-st ${x.tone}${x.cloud ? " p75-cs" : ""}">${x.cloud ? cloudI : ic(x.icon)}<b>${esc(x.word)}</b>${x.detail ? `<span>${esc(x.detail)}</span>` : ""}</li>`).join("")}</ul>`;
  const copyBtn = (label = "Copy") => `<button type="button" class="btn sm ghost" aria-label="${esc(label)}">${ic("copy")}${esc(label === "Copy the answer" || label === "Copy the question" ? "Copy" : label)}</button>`;

  function rowHTML(d, opt, open, whenTxt) {
    const v = view(d);
    const t = d.text;
    const ans = t.answer;
    const q = `“${esc(t.command)}”`;
    const meta = [appName(d) ? `<span>${esc(appName(d))}</span>` : "", `<span>${d.client === "linux" ? "Linux" : "Mac"}</span>`, `<span>Assistant · ${esc(v.it)}</span>`, `<span>${d.audio_sec} s</span>`].filter(Boolean);
    if (v.cloud) meta.push(`<span class="p75-cloud">${cloudI}cloud</span>`);
    let body;
    if (opt === "B") {
      const prev = ans ? `<div class="p75-prev"${dir(ans)}><b>→</b> ${esc(cut(flat(ans), 140))}</div>` : `<div class="p75-prev"><b>→</b> <i>${esc(v.status.word.toLowerCase())} — ${esc(v.status.why)}</i></div>`;
      body = `<button type="button" class="dk-txt p75-q"${dir(t.command)} aria-expanded="${open}">${ask()}${q}</button>${prev}<div class="dk-meta">${meta.join("")}</div>`;
    } else if (opt === "C") {
      body = `<div class="p75-chat"><span class="p75-bub me"${dir(t.command)}>${ask()}${q}</span>${ans ? `<div role="button" tabindex="0" class="p75-bub ans"${dir(ans)} aria-expanded="${open}"><span class="cl">${esc(ans)}</span></div>` : `<div role="button" tabindex="0" class="p75-bub ans none" aria-expanded="${open}">${esc(v.status.word)} — ${esc(v.status.why)}</div>`}</div><div class="dk-meta">${meta.join("")}</div>`;
    } else {
      // A: the answer is the headline (what Copy copies); with no answer the command is (text.copy = answer ?? command)
      const head = ans ? flat(ans) : t.command;
      body = `<button type="button" class="dk-txt"${dir(head)} aria-expanded="${open}">${esc(head)}</button><div class="dk-meta">${ans ? `<span class="p75-cmd">${ask()}${q}</span>` : ""}${meta.join("")}</div>`;
    }
    let det = "";
    if (open) {
      const busy = v.a.status === "running" || v.a.status === "confirm";
      const rows = [
        `<dt>You asked</dt><dd><span class="dk-t"${dir(t.command)}>${q}<span class="p75-tag">${esc(v.it)}</span></span>${copyBtn("Copy the question")}</dd>`,
        `<dt>Understood</dt><dd><span class="dk-t"${dir(v.a.understood)}>${esc(v.a.understood || "—")}</span></dd>`,
      ];
      if (ans) rows.push(`<dt>Answer</dt><dd class="p75-col" style="align-items:flex-start"><div style="flex:1;min-width:0"><div class="dk-t p75-ans"${dir(ans)}>${esc(ans)}</div>${v.cloud ? `<div class="p75-cnote">${cloudI}<span><b>Answered by ${esc(v.a.provider)} (cloud).</b> The matching transcript lines left this machine; audio stayed here. Set in Text model.</span></div>` : ""}</div>${copyBtn("Copy the answer")}</dd>`);
      else if (busy && v.a.status === "running") rows.push(`<dt>Answer</dt><dd><span class="p75-prog" role="status"><span class="bar"><i></i></span>Summarising part 2 of 4 · ${esc(v.by)}</span></dd>`);
      else rows.push(`<dt>Answer</dt><dd><span class="dk-t none">${v.a.status === "refused" ? "I can't do that. Try “summarise my last recording”, or say “help”." : v.a.status === "declined" ? "No answer — you said no to generating documents." : v.a.code === "no_choice" ? "No answer — 3 recordings matched “design review” and none was picked." : v.a.status === "confirm" ? "Waiting for your yes or no in the Mac app." : "No answer — the assistant needs a text model for that."}</span></dd>`);
      if (d.links?.length) rows.push(`<dt>Sources</dt><dd><span class="p75-src">${d.links.map((l, i) => `<a href="${esc(l.path)}"${dir(l.label)}>${d.links.length > 1 ? `<span class="n">[${i + 1}]</span>` : ""}${ic("note")}${esc(l.label)}</a>`).join("")}</span></dd>`);
      rows.push(`<dt>Steps</dt><dd class="block">${stepsHTML(v.long, true)}</dd>`);
      rows.push(`<dt>Take</dt><dd><span class="sub">${esc(appName(d) || "No app")} · Whisper Dictate ${d.client_version} on Mac · ${d.audio_sec} s question audio</span></dd>`);
      const tgt = d.links?.[0]?.label;
      const again = S.again ? `<div class="p75-rr" role="group" aria-label="Ask again">
          <label>Question <input type="text" value="${esc(t.command)}" aria-label="Question"></label>
          <span class="dk-note">Runs here with the Text model (sample-7b-instruct). Nothing is pasted; the new answer replaces this one. Documents still ask first.</span>
          <span class="cb"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Ask again</button></span></div>` : "";
      const conf = S.confirm ? `<div class="p75-conf" role="alertdialog" aria-label="Generate documents?">
          <p><b>Generate documents for “Weekly sync” with Claude · Anthropic?</b> A paid cloud call: the transcript is sent to Anthropic.</p>
          <span class="cb"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Generate</button></span></div>` : "";
      det = `<div class="dk-det" role="region" aria-label="Dictation details"><dl class="kv">${rows.join("")}</dl>
        <div class="dk-dacts"><button type="button" class="btn sm"${busy ? " disabled" : ""} aria-expanded="${!!S.again}">${ask()}${busy ? "Asking…" : "Ask again…"}</button>
        <button type="button" class="btn sm"${busy ? " disabled" : ""}>${ic("restart")}Re-transcribe question…</button>
        ${tgt ? `<a class="btn sm ghost" href="${esc(d.links[0].path)}">Open “${esc(cut(tgt, 22))}”</a>` : ""}${busy && v.a.status === "running" ? '<button type="button" class="btn sm ghost">Stop</button>' : ""}${v.a.code === "no_text_model" ? '<span class="dk-why">Ask again needs a text model — <a href="#/system?tab=text">set one up in Text model</a></span>' : ""}<span class="sp"></span>
        <button type="button" class="btn sm ghost danger"${busy ? " disabled" : ""}>Delete</button></div>${again}${conf}</div>`;
    }
    const acts = `<span class="dk-acts"><button type="button" class="btn sm" aria-label="${ans ? "Copy the answer" : "Copy the question"}">${ic("copy")}Copy</button><button type="button" class="iconbtn" aria-label="More for this dictation" aria-haspopup="menu">${ic("more")}</button></span>`;
    return {
      cls: `dk-it${open ? " open" : ""}`,
      html: `<div class="dk-when"><span>${esc(whenTxt)}</span><span class="schip ${v.status.tone}" aria-hidden="true">${v.status.word}</span></div>
      <div class="dk-body">${body}${opt === "C" ? "" : stepsHTML(v.short)}</div>
      <div class="dk-stat"><span class="schip ${v.status.tone}">${v.status.word}</span>${v.status.why ? `<small title="${esc(v.status.why)}">${esc(v.status.why)}</small>` : ""}</div>${acts}${det}`,
    };
  }

  // today's build draws an assistant entry as a plain Dictate take whose text is text.copy (answer ?? command)
  function drawRows(opt) {
    const data = (S.data || []).filter((d) => d.mode === "assistant");
    for (const li of $$(".dk-list > .dk-it")) {
      const txt = ($(".dk-txt", li)?.textContent || "").trim().replace(/\s+/g, " ");
      const d = data.find((x) => txt.startsWith(flat(x.text.copy || "").replace(/\s+/g, " ").slice(0, 20)));
      if (!d) continue;
      const r = rowHTML(d, opt, S.open === d.id, ($(".dk-when > span", li)?.textContent || "").trim());
      li.className = r.cls;
      li.innerHTML = r.html;
      li.dataset.p75 = d.id;
    }
  }

  function modeSelect(pick) {
    const sel = $('.sfilt select[aria-label="Mode"]');
    if (!sel) return null;
    sel.innerHTML = [["", "All modes"], ["dictate", "Dictate"], ["translate", "Translate"], ["edit", "Edit"], ["assistant", "Assistant"]].map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    sel.value = pick || "";
    return sel;
  }
  function clearBtn() {
    const sf = $(".sfilt");
    if (sf && !$(".clr", sf)) sf.insertAdjacentHTML("beforeend", '<button type="button" class="clr btn sm ghost">Clear</button>');
  }

  function filter() {
    drawRows("A");
    const sel = modeSelect("assistant");
    for (const li of $$(".dk-list > .dk-it")) if (!li.dataset.p75) li.remove();
    clearBtn();
    const foot = $(".dk-foot span");
    if (foot) foot.textContent = `Showing ${$$(".dk-list > .dk-it").length} dictations`;
    if (sel) {
      const r = sel.getBoundingClientRect();
      const lb = document.createElement("div");
      lb.className = "p75-lb";
      lb.setAttribute("aria-hidden", "true");
      lb.innerHTML = `<div>All modes</div><div>Dictate</div><div>Translate</div><div>Edit</div><div class="on">Assistant<small>questions you asked</small></div>`;
      lb.style.left = `${r.left + scrollX}px`;
      lb.style.top = `${r.bottom + scrollY + 4}px`;
      document.body.appendChild(lb);
    }
  }

  function empty() {
    modeSelect("assistant");
    clearBtn();
    const list = $(".dk-list");
    $(".dk-foot")?.remove();
    if (list) list.outerHTML = `<div class="sempty"><div class="ic">${ask().replace("p75-ask", "")}</div><h3>No questions yet</h3>
      <p>Press <b>⌃⌥A</b> and ask about your recordings — “summarise my last recording”, “what did we say about the budget?”, <bdi dir="rtl" style="white-space:nowrap">«لخّص آخر تسجيل»</bdi>.</p>
      <button type="button" class="btn">Clear filters</button></div>`;
  }

  // ---------------------------------------------------------------- 75-2: the Dictation card's fourth shortcut row
  function cardRow() {
    const card = $("#dict-card");
    const dl = card && $("dl.kv", card);
    if (!dl) return;
    const ed = $$(":scope > dt", dl).find((x) => /^Edit selection/.test(x.textContent)) || $$(":scope > dt", dl).find((x) => /^Translate/.test(x.textContent));
    ed.nextElementSibling.insertAdjacentHTML("afterend", `<dt>Ask assistant</dt><dd aria-live="polite"><span class="pill model">⌃⌥A</span><button type="button" class="btn sm">Change</button>
      <span class="rowhint">Press, ask about your recordings</span></dd>`);
    for (const el of $$("dd, .sub, p, span", card)) if (el.childNodes.length === 1 && el.firstChild.nodeType === 3 && /the three shortcuts/.test(el.textContent)) el.textContent = el.textContent.replace("the three shortcuts", "the four shortcuts");
  }

  // ---------------------------------------------------------------- 75-3: the Assistant settings
  const CMDS = [
    ["Summarise", "summarise my last recording", "لخّص آخر تسجيل", "asks first above 30 min"],
    ["Ask", "what did we say about the budget?", "ماذا قلت عن الميزانية؟", "answers from your transcripts, with sources"],
    ["Copy", "copy my last transcript", "انسخ آخر تفريغ", "no model needed"],
    ["Translate", "translate my last transcript to Arabic", "ترجم آخر تفريغ إلى الإنجليزية", ""],
    ["Documents", "make meeting notes for the weekly sync", "اعمل محضر اجتماع", "always asks first · names the provider"],
    ["Open", "open the dictation page", "افتح صفحة الإملاء", "no model needed"],
    ["Record", "start recording", "ابدأ التسجيل", "opens the Record page"],
    ["Read aloud", "read it aloud", "اقرأها بصوت عالٍ", "needs a voice"],
    ["Status", "is the worker online?", "هل العامل متصل؟", "no model needed"],
    ["Help", "what can you do?", "مساعدة", "no model needed"],
  ];
  const sw = (id, on, label, dis) => `<button type="button" role="switch" id="${id}" aria-checked="${on}" aria-label="${esc(label)}"${dis ? ' aria-disabled="true"' : ""} class="lswitch${on ? " on" : ""}"><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate" aria-hidden="true">${on ? "On" : "Off"}</span></button>`;
  function setCard(kind = "local", id = "p75-card", tag = "section") {
    const off = kind === "off";
    const cloud = kind === "cloud";
    const nomodel = kind === "nomodel";
    const voice = kind === "voice";
    const dirty = kind === "dirty";
    const model = cloud
      ? `<span class="pill warn">${cloudI}Cloud</span><span class="sub">OpenCode Go · sample-cloud-model — the Text model</span><a class="link" href="#/system?tab=text">Text model</a>
         <div class="tmwarn p75-wrap" style="margin:6px 0 0"><b>${ic("alert")}The transcript text leaves this machine</b><p>Summaries and answers send the matching transcript lines to OpenCode Go. Audio stays here. Open, copy, status and help never use the model.</p></div>`
      : nomodel
        ? `<span class="pill warn">No text model</span><span class="sub">open, copy, status and help still work · summaries and questions need one</span><a class="link" href="#/system?tab=text">Set up in Text model</a>`
        : `<span class="pill ok">sample-7b-instruct</span><span class="sub">LM Studio · the Text model · nothing leaves this machine</span><a class="link" href="#/system?tab=text">Text model</a>`;
    const head = `<div class="ch"><h2 id="h-${id}">Assistant</h2><span class="note left">ask about your recordings with ⌃⌥A</span><span class="p75-bar">${dirty ? '<span class="msg">1 change</span><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Save</button>' : '<button type="button" class="btn sm primary" disabled title="No changes">Save</button>'}</span></div>`;
    const rows = `<dl class="kv">
      <dt id="p75-on-l">Assistant</dt><dd>${sw("p75-on", !off, "Assistant")}<span class="sub">${off ? "the ⌃⌥A key is hidden on Mac and Linux · history keeps past answers" : "⌃⌥A on Mac · Meta+Alt+A on Linux"}</span></dd>
      ${off ? "" : `<dt>Model</dt><dd>${model}</dd>
      <dt id="p75-sp-l">Read answers aloud</dt><dd>${voice ? sw("p75-sp", true, "Read answers aloud") + '<span class="sub">English: Paradee · Arabic: no voice — Arabic answers stay text</span>' : sw("p75-sp", false, "Read answers aloud", true) + '<span class="sub">No voice installed —</span><a class="link" href="#/system?sec=voices">download one in Voices</a>'}</dd>
      <dt><label for="p75-long">Long summaries</label></dt><dd><span class="sub" style="margin:0">Ask first above</span><input id="p75-long" class="p75-num" type="number" value="${dirty ? 45 : 30}"><span class="sub" style="margin:0">minutes</span><span class="rowhint">about 1 minute per 20 minutes on the local model</span></dd>
      <dt><label for="p75-docs">Documents by voice</label></dt><dd><select id="p75-docs" class="sel"><option>Ask first</option><option>Off</option></select><span class="rowhint">always names the provider — it may be a paid cloud call</span></dd>
      <dt>What you can ask</dt><dd class="block"><button type="button" class="p75-disc" aria-expanded="${S.cmds !== false}">${S.cmds === false ? "▸" : "▾"} 10 commands, English and Arabic</button>
        ${S.cmds === false ? "" : `<table class="p75-cmds"><thead><tr><th>Command</th><th>Say</th><th>بالعربية</th><th></th></tr></thead><tbody>${CMDS.map(([c, en, ar, n]) => `<tr><td>${c}</td><td>“${esc(en)}”</td><td class="ar">«${esc(ar)}»</td><td class="n">${esc(n)}</td></tr>`).join("")}</tbody></table>
        <p class="p75-no">Not in v1: sending, deleting, changing settings and general questions — the assistant says “I can't do that”.</p>`}</dd>`}
    </dl>`;
    return `<${tag} class="card p75-set" id="${id}" aria-labelledby="h-${id}">${head}${rows}</${tag}>`;
  }
  const tileHTML = (kind) => `<b><span class="sysd-tn">Assistant</span>${kind === "off" ? '<span class="schip off">Off</span>' : kind === "nomodel" ? '<span class="schip warn">No text model</span>' : kind === "cloud" ? '<span class="schip warn">Cloud model</span>' : '<span class="schip ok">On</span>'}</b><small>${kind === "off" ? "⌃⌥A hidden" : "⌃⌥A · " + (kind === "cloud" ? "OpenCode Go" : kind === "nomodel" ? "open, copy, status only" : "sample-7b-instruct")}</small>`;
  function crumb(from, to) {
    $$("header *, .top *").forEach((e) => { if (e.childNodes.length === 1 && e.firstChild.nodeType === 3 && e.textContent.includes(from)) e.textContent = e.textContent.replace(from, to); });
  }
  function placeTile(panelId, afterRe, kind, crumbFrom) {
    const panel = $(`#${panelId}`);
    const nav = $(".sysd-nav", panel);
    const after = $$(".sysd-t", nav).find((t) => afterRe.test(t.textContent));
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "sysd-t";
    tile.innerHTML = tileHTML(kind);
    $$(".sysd-t", nav).forEach((t) => t.removeAttribute("aria-current"));
    tile.setAttribute("aria-current", "true");
    after.after(tile);
    $$(".sysd-sec", panel).forEach((s) => (s.hidden = true));
    const sec = document.createElement("div");
    sec.className = "sysd-sec";
    sec.id = "sysd-assistant";
    sec.innerHTML = setCard(kind);
    $(".sysd-main", panel).appendChild(sec);
    if (crumbFrom) crumb(crumbFrom, "Assistant");
  }
  function placeB() {
    const kv = $("#dict-card dl.kv");
    const dt = $$("dt", kv).find((d) => d.textContent.trim() === "Clean up");
    const dd = dt.nextElementSibling;
    const t = document.createElement("template");
    t.innerHTML = `<dt>Assistant</dt><dd><span class="pill ok">On</span><span class="sub">sample-7b-instruct · answers shown, not spoken · documents ask first</span><button type="button" class="btn sm" aria-expanded="true" aria-controls="p75-bcard">Settings…</button></dd>
      <div class="p75-span"><div class="p75-panel">${setCard("local", "p75-bcard", "div").replace('class="card p75-set"', 'class="p75-set"')}</div></div>`;
    dd.after(t.content);
  }

  try {
    if (["A", "B", "C"].includes(S.chg)) drawRows(S.chg);
    else if (S.chg === "filter") filter();
    else if (S.chg === "state") { if (S.state === "empty") empty(); else drawRows("A"); }
    else if (S.chg === "row") cardRow();
    else if (S.chg === "setA") placeTile("stpanel-machine", /^Dictation/, "local", "Dictation");
    else if (S.chg === "setB") placeB();
    else if (S.chg === "setC") placeTile("stpanel-text", /^Tone per app/, "local", null);
    else if (S.chg === "set") placeTile("stpanel-machine", /^Dictation/, S.state || "local", "Dictation");
  } catch (e) {
    console.log("p75 inject error", e && e.message);
  }
  window.__S75_APPLIED = true;
})();
