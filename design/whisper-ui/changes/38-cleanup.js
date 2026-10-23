/**
 * Design proposal #38 — Clean up transcript on the job view (P3.8 · S5). Injected prototype on the
 * real console. NOT production code; nothing is written to the app (no clean-up is started).
 *
 * Adds a `Text` group to the job toolbar (change 18), a state line under the toolbar, and swaps the
 * transcript text between the original and the cleaned version.
 *
 *   window.__C = { state, wrap }
 *
 *   state: "idle"     no clean-up yet, a text model is configured  → [Clean up transcript]
 *          "nomodel"  no text model configured                   → notice with a link to Wording
 *          "running"  cleaning up, 3 of 7 batches                → spinner + progress line
 *          "done"     finished, the view stays on Original (D8)   → Original|Cleaned + notice
 *          "cleaned"  showing the cleaned text                    → + the D9 export note
 *          "diff"     cleaned + Show changes on (changed words marked)
 *          "failed"   clean-up failed, the original is kept
 *          "remove"   remove-clean-up confirmation open
 *          "cloud"    cloud confirm before sending the text out (D3)
 *          "menu"     the clean-up overflow menu open
 *          "download" cleaned + the Download menu open (files follow the switch, D9)
 *   wrap: true adds the phone fix (the toolbar wraps instead of scrolling sideways) — change 38f
 *
 * The transcript text is SAMPLE DATA (design/whisper-ui/tools/p38-cleanup-sample.cjs).
 */
(function () {
  const O = Object.assign({ state: "idle", wrap: false }, window.__C || {});

  const CSS = `
/* ---- #38 clean up transcript ---- */
.acts.tb .tgrp-text { min-width: 0; }
.cl-btn .i { width: 13px; height: 13px; }
.cl-btn .sp { width: 11px; height: 11px; }
.cl-btn .cnt { font-family: var(--mono); font-size: 11.5px; font-feature-settings: normal; opacity: .85; }
.clsw { font-size: 12px; font-weight: 500; color: var(--text-2); white-space: nowrap; }
.seg.vt.cl-seg button { padding: 0 12px; }
/* running: a 2px progress line on the bottom edge of the sticky bar (no extra row) */
.actsbar.clrun { position: sticky; }
.actsbar.clrun:after { content: ""; position: absolute; left: 0; bottom: -1px; height: 2px; width: var(--clp, 43%); background: var(--primary); border-radius: 0 2px 2px 0; transition: width .3s; }
/* state line under the toolbar */
.cunote { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; padding: 9px 13px; font-size: 12.5px;
  color: var(--text-2); background: var(--surface); border-bottom: 1px solid var(--border); }
.cunote > svg { flex: none; }
.cunote.ok { background: var(--green-soft); border-bottom-color: color-mix(in srgb, var(--green) 28%, var(--border)); color: var(--green-ink); }
.cunote.err { background: var(--red-soft); border-bottom-color: color-mix(in srgb, var(--red) 30%, var(--border)); color: var(--red); }
.cunote.info { background: var(--inset); }
.cunote.confirm { background: var(--red-soft); border-bottom-color: color-mix(in srgb, var(--red) 35%, var(--border)); color: var(--text); }
.cunote.ask { background: var(--amber-soft); border-bottom-color: color-mix(in srgb, var(--amber) 35%, var(--border)); color: var(--text); }
.cunote .sp { flex: 1 1 auto; }
.cunote b { font-weight: 600; }
.cunote .btn { height: 26px; font-size: 12px; }
.cunote .iconbtn { color: currentColor; opacity: .8; }
/* changed words in the cleaned text: a shape signal (dotted underline), not colour alone */
.segs li.cchg { box-shadow: inset 2px 0 0 var(--green-ink); }
.cdw { text-decoration: underline dotted var(--green-ink); text-underline-offset: 3px; text-decoration-thickness: 1.5px; }
.cdw[data-tip] { position: relative; cursor: help; }
.cdw[data-tip]:hover:after, .cdw.tipshow:after { content: attr(data-tip); position: absolute; left: 0; bottom: calc(100% + 6px); z-index: 8;
  white-space: nowrap; background: var(--text); color: var(--surface); font-size: 11.5px; font-weight: 500;
  padding: 4px 8px; border-radius: var(--r-chip); box-shadow: 0 4px 14px rgba(16, 24, 40, .25); }
.menu .mh .micro { font-size: 10px; }
.menu .mh .sub2 { font-size: 11.5px; color: var(--muted); }
.tlab .clchip { margin-left: 5px; text-transform: none; letter-spacing: 0; color: var(--primary); }
/* 38f: below the two-column breakpoint the toolbar is a sideways scroller today, so Copy, Download
   and Generate sit off-screen. Wrapping shows every action; the sticky bar grows by ~2 rows. */
@media (max-width: 1180px) {
  .acts.tb.wrap { flex-wrap: wrap; row-gap: 8px; }
  .acts.tb.wrap .tgrow { display: none; }
  .acts.tb.wrap .tgrp-docs { flex-basis: 100%; }
}
@media (max-width: 700px) {
  .acts.tb.wrap { flex-wrap: wrap; row-gap: 8px; }
  .acts.tb.wrap .tgrow { display: none; }
  .acts.tb.wrap .tgrp-docs { flex-basis: 100%; }
  .acts.tb.wrap .tgrp { flex-wrap: wrap; min-width: 0; max-width: 100%; }
  .acts.tb.wrap .seg.vt { flex: 1 1 auto; }
  .acts.tb.wrap .seg.vt button { flex: 1; padding: 0 9px; font-size: 12.5px; }
  .cunote { padding: 10px 14px; }
  .cunote .btn { flex: 1 1 auto; }
  .cunote .sp { display: none; }
}
`;

  const st = document.createElement("style");
  st.id = "cl-css";
  if (!document.getElementById("cl-css")) document.head.appendChild(st);
  st.textContent = CSS;

  const svg = (d, cls) =>
    `<svg class="i${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const SPARK = svg("M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6 7.7 7.7M16.3 16.3l2.1 2.1M18.4 5.6 16.3 7.7M7.7 16.3l-2.1 2.1", "");
  const CHECK = svg("m20 6-11 11-5-5", "");
  const WARN = svg("M12 9v4M12 17h.01M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z", "");
  const INFO = svg("M12 16v-4M12 8h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "");
  const X = svg("M18 6 6 18M6 6l12 12", "");
  const DOTS = svg("M5 12h.01M12 12h.01M19 12h.01", "");

  /* ---------------------------------------------------------------- transcript text */
  const LINES = (window.__C38_LINES || []).map(([start, end, orig, clean]) => ({ start, end, orig, clean }));
  const CLEANED_STATES = ["cleaned", "diff", "download"];

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const toks = (s) => s.match(/\S+\s*/g) || [];

  /** Word diff → per-token HTML for the cleaned line, changed tokens wrapped in .cdw. */
  function diffLine(a, b) {
    const A = toks(a), B = toks(b);
    const n = A.length, m = B.length;
    const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--)
      for (let j = m - 1; j >= 0; j--)
        L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const ops = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (A[i] === B[j]) { ops.push({ t: "eq", s: A[i] }); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) { ops.push({ t: "del", s: A[i] }); i++; }
      else { ops.push({ t: "ins", s: B[j] }); j++; }
    }
    while (i < n) ops.push({ t: "del", s: A[i++] });
    while (j < m) ops.push({ t: "ins", s: B[j++] });
    return ops;
  }

  const STATS = { lines: 0, words: 0, chars: 0 };
  function lineHTML(o, c, mark) {
    const ops = diffLine(o, c);
    const changed = ops.some((x) => x.t !== "eq");
    if (changed) STATS.lines++;
    /* Show changes off → the cleaned text, plain: no marks at all */
    if (!mark) {
      for (const op of ops) if (op.t !== "eq") STATS.words++;
      return { html: esc(c), changed };
    }
    let html = "";
    let pending = "";
    for (const op of ops) {
      if (op.t === "del") { pending += op.s; continue; }
      if (op.t === "ins") {
        STATS.words++;
        const tip = pending ? ` data-tip="was: ${esc(pending.trim())}"` : "";
        html += `<span class="cdw"${mark ? tip : ""}>${esc(op.s)}</span>`;
        pending = "";
        continue;
      }
      if (pending) { STATS.words++; html += esc(op.s); pending = ""; }
      else html += esc(op.s);
    }
    return { html, changed };
  }
  // count once (deterministic), then render
  LINES.forEach((l) => {
    lineHTML(l.orig, l.clean, false);
    STATS.chars += l.orig.length;
  });
  const N_LINES = LINES.length;
  const LINES_CHANGED = STATS.lines;
  const WORDS_CHANGED = STATS.words;

  function paintTranscript(mark) {
    const lis = [...document.querySelectorAll(".segs li")];
    if (!lis.length) return;
    lis.forEach((li, i) => {
      const p = li.querySelector("p");
      const L = LINES[i];
      if (!p || !L) return;
      const r = lineHTML(L.orig, L.clean, mark);
      p.innerHTML = r.html;
      li.classList.toggle("cchg", mark && r.changed);
    });
  }

  /* ---------------------------------------------------------------- toolbar group */
  const s = O.state;
  const hasClean = ["done", "cleaned", "diff", "remove", "menu", "download"].includes(s);
  const cleaned = CLEANED_STATES.includes(s);
  const showChanges = s === "diff";

  function group(withLabel) {
    let inner = withLabel ? `<span class="tlab" aria-hidden="true">Text</span>` : "";
    if (hasClean) {
      inner +=
        `<div class="seg vt cl-seg" role="group" aria-label="Which text">` +
        `<button type="button" aria-pressed="${!cleaned}">Original</button>` +
        `<button type="button" aria-pressed="${cleaned}">Cleaned</button></div>`;
    }
    if (s === "running") {
      inner += `<button type="button" class="btn sm cl-btn" aria-disabled="true"><span class="spin" aria-hidden="true"></span>Cleaning up<span class="cnt">3/7</span></button>`;
    } else if (s === "failed") {
      inner += `<button type="button" class="btn sm cl-btn">${SPARK}Clean up transcript</button>`;
    } else if (hasClean) {
      inner += `<span class="mbtn mbtn-btn" style="position:relative"><button type="button" class="btn sm" aria-label="Clean-up options" aria-haspopup="menu" aria-expanded="${s === "menu"}">${DOTS}</button></span>`;
    } else {
      inner += `<button type="button" class="btn sm cl-btn">${SPARK}Clean up transcript</button>`;
    }
    if (cleaned) {
      inner +=
        `<span class="clsw">Show changes</span>` +
        `<label class="sw2" title="Show changes"><input type="checkbox"${showChanges ? " checked" : ""} aria-label="Show changes"><i></i></label>`;
    }
    return `<span class="tgrp tgrp-text" role="group" aria-label="Text">${inner}</span>`;
  }

  /* ---------------------------------------------------------------- state line */
  function note() {
    if (s === "nomodel")
      return `<div class="cunote">${WARN}<span><b>No text model yet.</b> Set one up in Wording to clean up a transcript.</span><span class="sp"></span><a class="btn sm" href="#/system?tab=text">Set up a text model</a><button type="button" class="iconbtn" aria-label="Dismiss">${X}</button></div>`;
    if (s === "done")
      return `<div class="cunote ok">${CHECK}<span><b>Cleaned text is ready</b> · ${LINES_CHANGED} lines changed</span><span class="sp"></span><button type="button" class="btn sm">View cleaned</button><button type="button" class="iconbtn" aria-label="Dismiss">${X}</button></div>`;
    if (s === "failed")
      return `<div class="cunote err">${WARN}<span><b>Clean up failed — the original transcript is unchanged.</b> The text model stopped answering.</span><span class="sp"></span><button type="button" class="btn sm">Try again</button><button type="button" class="iconbtn" aria-label="Dismiss">${X}</button></div>`;
    if (cleaned)
      return `<div class="cunote info">${INFO}<span>Exports and documents use the cleaned text — files are saved as <code class="mono">…_cleaned.txt</code>.</span></div>`;
    if (s === "remove")
      return `<div class="cunote confirm">${WARN}<span><b>Remove the cleaned text?</b> The original transcript stays, and exports go back to the original.</span><span class="sp"></span><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm dangerfill">Remove</button></div>`;
    if (s === "cloud")
      return `<div class="cunote ask">${WARN}<span><b>Send ${N_LINES} lines (${STATS.chars.toLocaleString("en-US")} characters) to OpenAI · gpt-4o-mini?</b> The text leaves this machine.</span><span class="sp"></span><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm">Send and clean up</button></div>`;
    return "";
  }

  /* ---------------------------------------------------------------- mount + keep alive */
  function apply() {
    const tb = document.querySelector(".acts.tb");
    const bar = document.querySelector(".actsbar");
    if (!tb || !bar) return;
    if (O.wrap) tb.classList.add("wrap");
    const docs = tb.querySelector('[aria-label="Documents"]') || tb.lastElementChild;
    if (docs) docs.classList.add("tgrp-docs");
    let g = tb.querySelector(".tgrp-text");
    if (!g) {
      const tpl = document.createElement("span");
      tpl.innerHTML = group(!O.inline);
      g = tpl.firstElementChild;
      if (O.inline) {
        /* B: inside the View group, right after Timestamps | Full text */
        const view = tb.querySelector('[aria-label="View"]');
        const seg = view && view.querySelector(".seg.vt");
        if (seg) {
          const sep = document.createElement("span");
          sep.className = "tsep";
          sep.setAttribute("aria-hidden", "true");
          seg.after(sep);
          sep.after(g);
        } else tb.insertBefore(g, docs);
      } else {
        const anchor = tb.querySelector('[aria-label="Transcript"]') || docs;
        if (anchor) tb.insertBefore(g, anchor);
        else tb.appendChild(g);
        /* keep the group separators even on both sides of the new group (hidden on a phone) */
        const sep = document.createElement("span");
        sep.className = "tsep tsep-text";
        sep.setAttribute("aria-hidden", "true");
        g.after(sep);
      }
    }
    bar.classList.toggle("clrun", s === "running");
    if (s === "running") bar.style.setProperty("--clp", "43%");
    const html = note();
    let n = document.querySelector(".cunote");
    if (html) {
      if (!n) {
        n = document.createElement("div");
        bar.after(n);
      }
      if (n.outerHTML !== html) n.outerHTML = html;
    } else if (n) n.remove();
    paintTranscript(s === "diff");
  }

  apply();
  let k = 0;
  const iv = setInterval(() => {
    apply();
    if (++k > 120) clearInterval(iv);
  }, 400);

  /* ---------------------------------------------------------------- menus (real React menus, re-labelled) */
  window.__C38_download = function () {
    document.querySelectorAll(".menu.tbmenu [role=menuitem]").forEach((it) => {
      if (it.querySelector(".sub")) return;
      const s2 = document.createElement("span");
      s2.className = "sub";
      s2.textContent = "cleaned";
      it.appendChild(s2);
    });
    const menu = document.querySelector(".menu.tbmenu");
    if (menu && !menu.querySelector(".mh")) {
      const h = document.createElement("div");
      h.className = "mh";
      h.innerHTML = `<div class="micro">Cleaned text</div><div class="sub2">Saved as …_cleaned.txt</div><hr>`;
      menu.prepend(h);
    }
    const docsLab = document.querySelector('.tgrp-docs .tlab');
    if (docsLab && !docsLab.querySelector(".clchip")) {
      const c = document.createElement("span");
      c.className = "clchip";
      c.textContent = "· cleaned";
      docsLab.appendChild(c);
    }
  };
  /** Prototype only: pin the "was: …" tooltip on the first changed word, so a capture does not need a hover. */
  window.__C38_tip = function () {
    const w = document.querySelector(".segs .cdw[data-tip]");
    if (w) w.classList.add("tipshow");
  };
  window.__C38_cleanmenu = function () {
    const host = document.querySelector(".tgrp-text .mbtn-btn");
    if (!host || host.querySelector(".menu")) return;
    const m = document.createElement("div");
    m.className = "menu";
    m.setAttribute("role", "menu");
    m.style.top = "calc(100% + 4px)";
    m.innerHTML =
      `<button type="button" role="menuitem">${SPARK}Clean up again</button>` +
      `<button type="button" role="menuitem" class="danger">${X}Remove clean-up</button>`;
    host.style.position = "relative";
    host.appendChild(m);
  };
})();
