/**
 * #74 Edit by voice (P8.1 item 3) — DESIGN PROTOTYPE, injected into the running console for review captures.
 * Not production code: the build agent implements the approved changes in React (see mockups/p74-edit-by-voice.md).
 *
 * window.__S74 = {
 *   chg:   "A" | "B" | "C"   74-1 — how an edit entry shows on the Dictation page (A text-first · B instruction-first ·
 *                            C like A with a word diff when opened). Needs `data` = the [sample] takes (tools/p74-sample.cjs).
 *        · "filter"         74-1 — the Mode filter gains Edit (drawn on A, Mode = Edit picked, list open)
 *        · "state"          74-1 states on A (state = rerun | running | guard | copied | nomodel | noedits)
 *        · "row"            74-2 — the Dictation card's third shortcut row "Edit selection ⌃⌥E"
 *   data:  the Dictation entries the page was given (to find the edit rows and draw them)
 *   open:  the id of the entry drawn open
 * }
 * Sets window.__S74_APPLIED = true when done. Classes are prefixed `p74-`, except the app's own (.dk-*, .kv, .btn,
 * .schip, .pill, .rowhint, .sempty, .sel) which are reused on purpose.
 */
(function () {
  const S = window.__S74 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"/></svg>`;
  // new sprite symbol `i-pencil` (24-grid, 2 px stroke like the rest of the sprite)
  const pencil = `<svg class="i p74-pen" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="m13.5 6.5 4 4" fill="none" stroke="currentColor" stroke-width="2"/></svg>`;
  const rtl = (t) => /[؀-ۿ]/.test(t || "");
  const dir = (t) => (rtl(t) ? ' dir="rtl"' : "");
  const cut = (t, n) => (t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t);

  const CSS = `
  .p74-pen { width: 13px; height: 13px; flex: none; }
  .dk-meta > .p74-ins { color: var(--text-2); font-weight: 600; display: inline-flex; align-items: center; gap: 5px; }
  .dk-meta > .p74-ins .p74-pen { color: var(--primary); }
  .p74-q { color: var(--text-2); }
  .dk-txt.p74-instr { font-weight: 600; }
  .p74-prev { font-size: 12.5px; color: var(--muted); display: flex; gap: 6px; align-items: baseline; min-width: 0; overflow: hidden; white-space: nowrap; }
  .p74-prev span { overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .p74-prev .to { flex: none; color: var(--faint); }
  .p74-prev .res { color: var(--text-2); }
  .p74-op { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; margin-left: 8px; border-radius: var(--r-pill, 999px); background: var(--inset); border: 1px solid var(--border); font-size: 11.5px; font-weight: 600; color: var(--text-2); white-space: nowrap; vertical-align: 1px; }
  .dk-tag.p74-copied { background: var(--inset); color: var(--text-2); }
  .p74-diff { font-size: 13px; line-height: 1.6; color: var(--text); white-space: pre-wrap; overflow-wrap: anywhere; min-width: 0; }
  .p74-diff del, .p74-dleg del { color: var(--red); text-decoration: line-through; text-decoration-thickness: 1.5px; background: var(--red-soft); border-radius: 3px; padding: 0 2px; }
  .p74-diff ins, .p74-dleg ins { color: var(--green-ink); text-decoration: none; background: var(--green-soft); border-radius: 3px; padding: 0 2px; font-weight: 600; }
  .p74-dleg { display: flex; gap: 12px; font-size: 11.5px; color: var(--muted); margin-top: 6px; }
  .p74-dleg del, .p74-dleg ins { font-size: 11.5px; }
  .p74-cbtns { display: flex; gap: 6px; flex: none; }
  .p74-two { display: grid; gap: 4px; min-width: 0; }
  .dk-det .kv dd.p74-col { flex-direction: column; align-items: stretch; gap: 8px; }
  .p74-rr { display: flex; gap: 10px 14px; align-items: center; flex-wrap: wrap; padding: 12px 13px; border-top: 1px solid var(--row); }
  .p74-rr label { display: inline-flex; align-items: center; gap: 8px; font-size: 12.5px; font-weight: 600; flex: 1 1 360px; max-width: 560px; }
  .p74-rr input { flex: 1; height: 30px; padding: 0 10px; border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; min-width: 0; color: var(--text); }
  .p74-rr .dk-note { flex: 1 1 260px; font-size: 12px; color: var(--muted); }
  .p74-rr .cb { display: flex; gap: 8px; margin-left: auto; }
  .p74-lb { position: absolute; z-index: 50; min-width: 190px; padding: 4px; border-radius: 8px; background: var(--surface); border: 1px solid var(--border-strong); box-shadow: 0 10px 30px rgba(0,0,0,.18); font-size: 13px; }
  .p74-lb div { height: 28px; display: flex; align-items: center; gap: 8px; padding: 0 10px 0 26px; border-radius: 5px; position: relative; color: var(--text); }
  .p74-lb div.on { background: var(--primary); color: #fff; }
  .p74-lb div.on::before { content: "✓"; position: absolute; left: 9px; }
  .p74-lb small { margin-left: auto; color: inherit; opacity: .65; font-size: 11.5px; }
  .p74-new { outline: 2px dashed var(--primary); outline-offset: 3px; border-radius: 4px; }
  @media (max-width: 700px) {
    .p74-prev { white-space: normal; display: block; }
    .p74-cbtns .btn, .p74-rr .btn { min-height: 44px; height: 44px; }
    .p74-rr label { flex-basis: 100%; max-width: none; }
    .p74-rr input { height: 44px; }
    .p74-rr .cb { width: 100%; }
    .p74-rr .cb .btn { flex: 1; }
    .dk-det .kv dd.p74-col .p74-cbtns { flex-wrap: wrap; }
  }`;
  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  // ---------------------------------------------------------------- words (spec §4.2)
  const LANG = { ar: "Arabic", en: "English", fr: "French", de: "German", es: "Spanish" };
  const OP = { formal: "Formal", casual: "Casual", shorter: "Shorter", longer: "Longer", grammar: "Fix grammar", bullets: "Bullet points", cleanup: "Clean up", free: "Your words" };
  const opWord = (e) => (e.op === "translate" ? `Translate → ${LANG[e.target] || e.target}` : OP[e.op] || "Edit");
  const GUARD = {
    "guard:length": (op) => (op === "shorter" ? "the rewrite wasn't shorter" : op === "longer" ? "the rewrite wasn't longer" : "the rewrite changed the length too much"),
    "guard:language": () => "the rewrite changed the language",
    "guard:code": () => "the rewrite changed code",
    "guard:list": () => "the rewrite wasn't a list",
    "guard:echo": () => "the model echoed the instruction",
    "guard:empty": () => "the model answered nothing",
    unchanged: () => "the model changed nothing",
  };
  const COPIED = { terminal: "Terminal is copy-only", moved: "the selection changed", readonly: "the text was read-only", access: "Accessibility is off" };
  const appName = (d) => (d.app?.site ? `${d.app.site[0].toUpperCase()}${d.app.site.slice(1)} (site)` : d.app?.name || "Unknown app");

  function view(d) {
    const s = d.steps || {};
    const e = s.edit || {};
    const p = s.paste;
    const app = appName(d);
    const why = e.code === "not_an_edit" ? "not an edit"
      : e.code === "no_text_model" ? "no text model"
      : e.status === "timeout" || e.status === "client-timeout" ? `took too long (${Math.round(e.sec || 30)} s)`
      : e.reason ? (GUARD[e.reason] || (() => e.reason))(e.op) : e.code || "";
    let status;
    if (e.status === "running") status = { tone: "busy", word: "Editing", why: `re-running on ${e.model || "the text model"}` };
    else if (s.transcribe?.status === "failed") status = { tone: "bad", word: "Failed", why: "no instruction heard · text unchanged" };
    else if (e.status === "ok" && p?.status === "pasted") status = { tone: "ok", word: "Replaced", why: "" };
    else if (e.status === "ok" && p?.status === "copied") status = { tone: "ok", word: "Copied", why: `${COPIED[p.reason] || "copied"} · paste with ⌘V` };
    else status = { tone: "warn", word: "Not changed", why: `${why} · text unchanged` };
    const short = [{ tone: "ok", icon: "check", word: "Heard", detail: "Turbo" }];
    const long = [{ tone: "ok", icon: "check", word: "Heard", detail: `“${d.text.instruction}” — Turbo · ${s.transcribe?.sec ?? 0.6} s` }];
    if (e.status === "ok") {
      short.push({ tone: "ok", icon: "check", word: "Edited", detail: opWord(e) });
      long.push({ tone: "ok", icon: "check", word: "Edited", detail: `${opWord(e)} — ${e.model} · ${e.sec} s${e.via === "copy" ? " · selection read with ⌘C" : ""}` });
    } else if (e.status === "running") {
      short.push({ tone: "busy", icon: "restart", word: "Editing", detail: opWord(e) });
      long.push({ tone: "busy", icon: "restart", word: "Editing", detail: `${opWord(e)} — ${e.model}` });
    } else {
      const bad = e.code === "no_text_model" || e.status === "failed";
      short.push({ tone: bad ? "bad" : "warn", icon: bad ? "x" : "alert", word: "Not edited", detail: why });
      long.push({ tone: bad ? "bad" : "warn", icon: bad ? "x" : "alert", word: "Not edited", detail: `${why} — ${opWord(e)}${e.model ? ` · ${e.model}` : ""}${e.sec ? ` · ${e.sec} s` : ""}` });
    }
    if (p?.status === "pasted") {
      short.push({ tone: "ok", icon: "check", word: "Replaced", detail: `in ${d.app?.name}` });
      long.push({ tone: "ok", icon: "check", word: "Replaced", detail: `in ${app} with ⌘V — ⌘Z in ${d.app?.name} brings the original back` });
    } else if (p?.status === "copied") {
      short.push({ tone: "ok", icon: "check", word: "Copied", detail: COPIED[p.reason] || "" });
      long.push({ tone: "ok", icon: "check", word: "Copied", detail: `${COPIED[p.reason] || ""} — the selection was left as it was` });
    }
    return { status, short, long, app, why, e, p };
  }

  const stepsHTML = (list, isLong) => `<ul class="dk-steps${isLong ? " long" : ""}" aria-label="Steps">${list.map((x) =>
    `<li class="dk-st ${x.tone}">${ic(x.icon)}<b>${esc(x.word)}</b>${x.detail ? `<span>${esc(x.detail)}</span>` : ""}</li>`).join("")}</ul>`;

  const copyBtn = (label, ghost = true) => `<button type="button" class="btn sm${ghost ? " ghost" : ""}" aria-label="Copy ${esc(label)}">${ic("copy")}${esc(label)}</button>`;

  // a word diff (LCS on words; whitespace kept) — option C
  function diff(a, b) {
    const A = a.split(/(\s+)/).filter((x) => x !== ""), B = b.split(/(\s+)/).filter((x) => x !== "");
    const n = A.length, m = B.length, L = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0, out = "";
    const del = [], ins = [];
    const flush = () => { if (del.join("").trim()) out += `<del>${esc(del.join("").trim())}</del> `; if (ins.join("").trim()) out += `<ins>${esc(ins.join("").trim())}</ins> `; del.length = 0; ins.length = 0; };
    while (i < n && j < m) {
      if (A[i] === B[j]) { flush(); out += esc(A[i]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) del.push(A[i++]);
      else ins.push(B[j++]);
    }
    while (i < n) del.push(A[i++]);
    while (j < m) ins.push(B[j++]);
    flush();
    return out.replace(/ +/g, " ");
  }

  function rowHTML(d, opt, open, whenTxt) {
    const v = view(d);
    const t = d.text;
    const result = t.edited;
    const head = result ?? t.original;
    const q = `“${esc(t.instruction)}”`;
    const meta = [`<span>${esc(d.app?.name || "")}</span>`, "<span>Mac</span>", `<span>Edit · ${esc(opWord(v.e))}</span>`, `<span>${d.audio_sec} s</span>`];
    let txt, extra = "";
    if (opt === "B") {
      txt = `<button type="button" class="dk-txt p74-instr" aria-expanded="${open}"><span class="p74-q">${q}</span></button>`;
      extra = `<div class="p74-prev"><span${dir(t.original)}>${esc(cut(t.original, 48))}</span><span class="to">${result ? "→" : "—"}</span><span class="res"${dir(result)}>${result ? esc(cut(result, 60)) : "not changed"}</span></div>`;
    } else {
      txt = `<button type="button" class="dk-txt"${dir(head)} aria-expanded="${open}">${esc(head)}</button>`;
      meta.unshift(`<span class="p74-ins">${pencil}${q}</span>`);
    }
    let det = "";
    if (open) {
      const pastedTag = v.p?.status === "pasted" ? '<span class="dk-tag">replaced</span>' : v.p?.status === "copied" ? '<span class="dk-tag p74-copied">copied</span>' : "";
      const resNote = v.e.status === "running" ? "editing…" : `not changed — ${v.why}`;
      const rows = [
        `<dt>Instruction</dt><dd><span class="dk-t">${q}<span class="p74-op">${esc(opWord(v.e))}</span></span></dd>`,
      ];
      if (opt === "C" && result) {
        rows.push(`<dt>Change</dt><dd class="p74-col"><div class="p74-two"><div class="p74-diff"${dir(result)}>${rtl(result) ? `<del>${esc(t.original)}</del> <ins>${esc(result)}</ins>` : diff(t.original, result)}</div>
          <div class="p74-dleg"><span><del>removed</del></span><span><ins>added</ins></span>${pastedTag}</div></div>
          <span class="p74-cbtns">${copyBtn("Copy original")}${copyBtn("Copy result")}</span></dd>`);
      } else {
        rows.push(`<dt>Original</dt><dd><span class="dk-t"${dir(t.original)}>${esc(t.original)}</span>${copyBtn("Copy")}</dd>`);
        rows.push(result
          ? `<dt>Result</dt><dd><span class="dk-t"${dir(result)}>${esc(result)}${pastedTag}</span>${copyBtn("Copy")}</dd>`
          : `<dt>Result</dt><dd><span class="dk-t none">${esc(resNote)}</span></dd>`);
      }
      rows.push(`<dt>Steps</dt><dd class="block">${stepsHTML(v.long, true)}</dd>`);
      rows.push(`<dt>Take</dt><dd><span class="sub">${esc(v.app)} · Whisper Dictate ${d.client_version} on Mac · ${d.audio_sec} s instruction audio</span></dd>`);
      const busy = v.e.status === "running";
      const rr = S.rerun ? `<div class="p74-rr" role="group" aria-label="Re-run edit">
          <label>Instruction <input type="text" value="${esc(t.instruction)}" aria-label="Instruction"></label>
          <span class="dk-note">Runs on the original with the text model. Nothing is pasted — the new result replaces this one, ready to copy.</span>
          <span class="cb"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Re-run edit</button></span></div>` : "";
      det = `<div class="dk-det" role="region" aria-label="Dictation details"><dl class="kv">${rows.join("")}</dl>
        <div class="dk-dacts"><button type="button" class="btn sm"${busy ? " disabled" : ""} aria-expanded="${!!S.rerun}">${pencil}${busy ? "Editing…" : "Re-run edit…"}</button>
        <button type="button" class="btn sm"${busy ? " disabled" : ""}>${ic("restart")}Re-transcribe instruction…</button>
        <a class="btn sm ghost">Open recording</a>${v.e.code === "no_text_model" ? '<span class="dk-why">Re-run needs a text model — <a href="#/system?tab=text">set one up in Wording</a></span>' : ""}<span class="sp"></span>
        <button type="button" class="btn sm ghost danger"${busy ? " disabled" : ""}>Delete</button></div>${rr}</div>`;
    }
    return {
      cls: `dk-it${open ? " open" : ""}`,
      html: `<div class="dk-when"><span>${esc(whenTxt)}</span><span class="schip ${v.status.tone}" aria-hidden="true">${v.status.word}</span></div>
      <div class="dk-body">${txt}${extra}<div class="dk-meta">${meta.join("")}</div>${stepsHTML(v.short)}</div>
      <div class="dk-stat"><span class="schip ${v.status.tone}">${v.status.word}</span>${v.status.why ? `<small title="${esc(v.status.why)}">${esc(v.status.why)}</small>` : ""}</div>
      <span class="dk-acts"><button type="button" class="btn sm" aria-label="Copy ${result ? "the result" : "the original"}">${ic("copy")}Copy</button><button type="button" class="iconbtn" aria-label="More for this dictation" aria-haspopup="menu">${ic("more")}</button></span>${det}`,
    };
  }

  // the edit rows on the page: today's build draws them as plain takes whose text is text.copy (edited ?? original)
  function drawRows(opt) {
    const data = (S.data || []).filter((d) => d.mode === "edit");
    for (const li of $$(".dk-list > .dk-it")) {
      const txt = ($(".dk-txt", li)?.textContent || "").trim();
      const d = data.find((x) => txt.startsWith((x.text.copy || "").slice(0, 24)));
      if (!d) continue;
      const r = rowHTML(d, opt, S.open === d.id, ($(".dk-when > span", li)?.textContent || "").trim());
      li.className = r.cls;
      li.innerHTML = r.html;
      li.dataset.p74 = d.id;
    }
  }

  function modeSelect(pick) {
    const sel = $('.sfilt select[aria-label="Mode"]');
    if (!sel) return null;
    sel.innerHTML = [["", "All modes"], ["dictate", "Dictate"], ["translate", "Translate"], ["edit", "Edit"]].map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    sel.value = pick || "";
    return sel;
  }

  function filter() {
    drawRows("A");
    const sel = modeSelect("edit");
    for (const li of $$(".dk-list > .dk-it")) if (!li.dataset.p74) li.remove();
    const sf = $(".sfilt");
    if (sf && !$(".clr", sf)) sf.insertAdjacentHTML("beforeend", '<button type="button" class="clr">Clear</button>');
    const foot = $(".dk-foot span");
    if (foot) foot.textContent = `Showing ${$$(".dk-list > .dk-it").length} dictations`;
    if (sel) {
      // a drawn list (the browser's own <select> list can't be captured): what the options say
      const r = sel.getBoundingClientRect();
      const lb = document.createElement("div");
      lb.className = "p74-lb";
      lb.setAttribute("aria-hidden", "true");
      lb.innerHTML = `<div>All modes</div><div>Dictate</div><div>Translate</div><div class="on">Edit<small>selection by voice</small></div>`;
      lb.style.left = `${r.left + scrollX}px`;
      lb.style.top = `${r.bottom + scrollY + 4}px`;
      document.body.appendChild(lb);
    }
  }

  function noEdits() {
    modeSelect("edit");
    const sf = $(".sfilt");
    if (sf && !$(".clr", sf)) sf.insertAdjacentHTML("beforeend", '<button type="button" class="clr">Clear</button>');
    const list = $(".dk-list");
    $(".dk-foot")?.remove();
    if (list) list.outerHTML = `<div class="sempty"><div class="ic">${pencil.replace("p74-pen", "")}</div><h3>No edits yet</h3>
      <p>Select some text in any app, press <b>⌃⌥E</b> and say how to change it — “make it formal”, “shorter”, “translate to Arabic”.</p>
      <button type="button" class="btn">Clear filters</button></div>`;
  }

  function cardRow() {
    const card = $("#dict-card");
    const dl = card && $("dl.kv", card);
    if (!dl) return;
    const dts = $$(":scope > dt", dl);
    const tr = dts.find((x) => /^Translate/.test(x.textContent));
    if (!tr) return;
    const dd = tr.nextElementSibling;
    dd.insertAdjacentHTML("afterend", `<dt>Edit selection</dt><dd aria-live="polite"><span class="pill model">⌃⌥E</span><button type="button" class="btn sm">Change</button>
      <span class="rowhint">Select text, press, say how to change it</span></dd>`);
    // the uninstall sentence counts the shortcuts
    for (const el of $$(".dict-rm .sub, .rmrow .sub", card)) el.textContent = el.textContent.replace("the two shortcuts", "the three shortcuts");
  }

  try {
    if (["A", "B", "C"].includes(S.chg)) drawRows(S.chg);
    else if (S.chg === "filter") filter();
    else if (S.chg === "state") { if (S.state === "noedits") noEdits(); else drawRows("A"); }
    else if (S.chg === "row") cardRow();
  } catch (e) {
    console.log("p74 inject error", e && e.message);
  }
  window.__S74_APPLIED = true;
})();
