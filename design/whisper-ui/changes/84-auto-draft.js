/**
 * #84 My notes drafted from what you said — DESIGN PROTOTYPE injected into the live console for review captures.
 * Not production code (see mockups/p84-auto-draft-spec.md). Reuses .spstrip / .btn / .spin / .kv / Switch markup.
 *
 * window.__S84 = { chg, state }
 *   "btn"     84-1  strip above the Your notes editor (empty note)
 *                   state: ready | drafting | failed | no_me | not_diarized | not_matched | too_little
 *   "drafted" 84-2  badge strip above a drafted note        state: full (ai_draft = 1) | append (to-dos added)
 *   "tile"    84-3  Settings → Notes: "Draft my notes automatically" switch
 * The note bodies (drafted text) are set by the review script on the GET answer, so the real editor renders them.
 * Model name = the live text model setting; speaker numbers and percentages are [sample].
 */
(function () {
  const S = window.__S84 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;
  const css = `
    .ne-wrap > .spstrip.p84 { max-width: 1180px; }
    .spstrip.p84:not(.bad) > svg.i { color: var(--violet); }
    .spstrip.p84.drafted { background: color-mix(in srgb, var(--violet) 7%, var(--surface)); border-color: color-mix(in srgb, var(--violet) 30%, var(--border)); }
    .spstrip.p84 .spin { color: var(--violet); }
    @media (max-width: 760px) { .spstrip.p84 { flex-wrap: wrap; align-items: flex-start; } .spstrip.p84 > span:not(.end):not(.spin) { flex: 1 1 0; min-width: 0; } .spstrip.p84 > svg.i, .spstrip.p84 > .spin { margin-top: 3px; } .spstrip.p84 .end { flex-basis: 100%; margin-left: 0; } .spstrip.p84 .btn { height: 40px; } }`;
  const add = (html) => {
    document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
    $(".ne-wrap").insertAdjacentHTML("afterbegin", html);
  };
  const strip = (cls, icon, text, btn = "") =>
    `<div class="spstrip p84 ${cls}" role="status">${icon}<span>${text}</span>${btn ? `<span class="end">${btn}</span>` : ""}</div>`;
  const model = S.model || "deepseek-v4.1-flash";
  const cloud = S.cloud !== false;
  const where = cloud ? `${model} · cloud: your lines leave this machine` : `${model} · local`;

  if (S.chg === "btn") {
    const fix = (t) => `<span class="muted">${t}</span>`;
    const B = {
      ready: strip("", ic("spark"),
        `<b>You speak here as Speaker 2</b> (82 % match) — draft your notes and to-dos from your lines. ${fix(where)}`,
        `<button type="button" class="btn sm primary">${ic("spark")}Draft from what I said</button>`),
      drafting: strip("", `<span class="spin" aria-hidden="true"></span>`,
        `<b>Drafting from what you said…</b> part 1 of 2 · you can leave this page. ${fix("Typing here stops the draft.")}`),
      failed: strip("bad", ic("alert"),
        `<b>Couldn't draft</b> — the answer repeated the transcript instead of drafting from it.`,
        `<button type="button" class="btn sm">Try again</button>`),
      no_me: strip("", ic("people"),
        `<b>Your voice isn't marked yet</b> — nobody is set as This is me. ${fix("Fix: Speakers tab → ⋯ on your speaker → This is me.")}`,
        `<button type="button" class="btn sm">Open Speakers</button>`),
      not_diarized: strip("", ic("people"),
        `<b>Speakers aren't found in this recording</b>, so your lines can't be picked out. ${fix("Fix: Re-run ▾ → Find speakers.")}`,
        `<button type="button" class="btn sm">${ic("people")}Find speakers</button>`),
      not_matched: strip("", ic("people"),
        `<b>No speaker here matched your voice</b> — closest Speaker 2 at 61 %, 65 % needed. ${fix("Fix: if that's you, Speakers tab → Speaker 2 → This is me.")}`,
        `<button type="button" class="btn sm">Open Speakers</button>`),
      too_little: strip("", ic("people"),
        `<b>You said too little here to draft from</b> (under 200 characters). ${fix("Write your notes as usual.")}`),
    };
    add(B[S.state || "ready"]);
  }

  if (S.chg === "drafted") {
    add(S.state === "append"
      ? strip("drafted", ic("spark"),
          `<b>3 to-dos added at the end</b> from what you said · ${model}`,
          `<button type="button" class="btn sm">Undo</button>`)
      : strip("drafted", ic("spark"),
          `<b>Drafted from what you said</b> · not used by the AI summary until you edit it`,
          `<button type="button" class="btn sm">Undo</button>`));
  }

  if (S.chg === "tile") {
    const dt = $("#set-notes-l"), dd = dt.nextElementSibling;
    const dt2 = dt.cloneNode(true), dd2 = dd.cloneNode(true);
    dt2.id = "set-draft-l";
    dt2.textContent = "Draft my notes automatically";
    const sw = dd2.querySelector("[role=switch], button, input");
    if (sw) (sw.id = "set-draft"), sw.setAttribute("aria-labelledby", "set-draft-l"), sw.setAttribute("aria-describedby", "set-draft-h");
    const sub = dd2.querySelector(".sub");
    sub.id = "set-draft-h";
    sub.innerHTML = `After a recording, your notes and to-dos are drafted from your own lines — only when your voice is matched (65 %+ or This is me). A note you already wrote in gets only the to-dos, at the end. A cloud text model is used only while cloud is allowed.`;
    dd.after(dt2, dd2);
    // the tile in the left list says it too
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let t; (t = tw.nextNode()); ) if (t.data.includes("a note per recording")) t.data = t.data.replace("a note per recording", "a note per recording · drafts on");
  }
})();
