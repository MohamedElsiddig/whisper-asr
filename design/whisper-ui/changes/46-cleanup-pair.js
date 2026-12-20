/**
 * Design proposal #46 — **Cleaned vs original**, on its own page, with a per-run text model.
 * Injected prototype on the real console (design only; nothing is written to the app, no clean-up is
 * started, no model is called).
 *
 *   window.__C46 = { state, theme? }
 *
 *   state: "done"            a clean-up exists → the pair, original left, cleaned right
 *          "nocopy"          no clean-up yet → the empty start block + the header's Clean up transcript
 *          "running"         first run: progress + Stop, no grid
 *          "running-again"   re-run: progress + Stop, the previous copy still on screen
 *          "failed"          the first run failed: the model's reason + Try again / Change model
 *          "failed-again"    a re-run failed while a good copy from another model is on screen
 *          "stale-edits"     lines were edited after the clean-up (original keeps the edits)
 *          "stale-transcript" a transcript swap (variants) left the copy misaligned → banner, no grid
 *          "stale-filter"    the hidden-lines filter changed after the clean-up
 *          "confirm-reclean" re-running replaces the cleaned text → inline confirm
 *          "confirm-cloud"   the cloud is the chosen source → inline confirm naming the provider
 *          "picker"          the four-source model picker open (per-run override)
 *          "notready"        the copy's model is gone from this machine
 *          "runs"            the run log open (attribution history)
 *          "empty"           the job has no transcript at all
 *          "notfound"        the job id is unknown
 *          "loading"         the cleaned lines are still loading
 *
 * Everything numeric or textual inside the transcript is SAMPLE DATA (the app's own job is a private
 * recording); the machine name, the GPU and the model names are the real ones for this laptop.
 *
 * The card is Compare's card: `.page > .card.cmp`, `.ch.cmph`, `.cstrip`, `.ctool`, `.cgrid/.crow/.ctag`,
 * `.dw`, `.clab`, `.foot`, `.cprog`, `.cstart`, `.cunote`, `.seg`, `.pbtn`… — the only new classes are the
 * ones listed in the CSS below, prefixed `cp` / scoped to `.cpair`.
 */
(function () {
  const O = Object.assign({ state: "done" }, window.__C46 || {});
  const S = O.state;

  /* ---------------------------------------------------------------- styles (one block) */
  const CSS = `
/* ===================== change 46 — cleaned vs original ===================== */
.cpair .ch .ml { font-size: 11px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--muted); }
.cpair .ch .cpick { display: inline-flex; align-items: center; gap: 7px; height: 30px; max-width: 250px;
  padding: 0 8px 0 10px; border: 1px solid var(--btn-border); border-radius: var(--r-ctl);
  background: var(--surface); font-size: 12px; font-weight: 600; color: var(--text);
  box-shadow: var(--btn-shadow); cursor: pointer; white-space: nowrap; }
.cpair .ch .cpick:hover { background: var(--inset); border-color: color-mix(in srgb, var(--btn-border) 70%, var(--text)); }
.cpair .ch .cpick[aria-expanded=true] { border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
.cpair .ch .cpick .src { font-weight: 500; color: var(--muted); }
.cpair .ch .cpick .nm { overflow: hidden; text-overflow: ellipsis; font-family: var(--mono); font-size: 11.5px; font-feature-settings: normal; }
.cpair .ch .cpick .i { color: var(--muted); flex: none; }
.cpair .ch .cpick[aria-disabled=true] { color: var(--faint); background: var(--inset); box-shadow: none; cursor: not-allowed; }
.cpair .ch .end { gap: 8px; }
.cpair .ch .end .pkwrap { flex: 0 0 auto; }

/* the picker: 460px popover, right-aligned under the header trigger; the phone keeps the bottom sheet */
.cpair .pkwrap { position: relative; }
.cpair .pkwrap .pkpop { left: auto; right: 0; width: 460px; }
.cpair .pkpop .grp { display: flex; align-items: center; gap: 8px; padding: 8px 8px 3px;
  font-size: 10.5px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--faint); }
.cpair .pkpop .grp .gst { margin-left: auto; font-size: 10.5px; font-weight: 500; letter-spacing: 0;
  text-transform: none; color: var(--muted); white-space: nowrap; }
.cpair .pkpop .pkl li.off { display: grid; grid-template-columns: 16px minmax(0, 1fr); align-items: center;
  gap: 8px; padding: 7px 8px; border-radius: var(--r-chip); color: var(--faint); font-size: 12px; cursor: not-allowed; }
.cpair .pkpop .pkl li.off code { font-family: var(--mono); font-size: 11.5px; font-feature-settings: normal; }
.cpair .pkpop .pkft .chk { display: flex; align-items: center; gap: 7px; font-size: 11.5px; color: var(--text-2); cursor: pointer; }
.cpair .pkpop .pkft .chk input { margin: 0; }
.cpair .pkpop .pkft .res { color: var(--green-ink); font-weight: 600; }
.cpair .pkpop .pkft .res.bad { color: var(--red); }

/* the run log: a small popover under the strip's "earlier runs" link */
.cpair .cstrip .runs { position: relative; }
.cpair .cstrip .runs > button { border: 0; background: none; padding: 0; font: inherit; color: var(--primary);
  font-weight: 600; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.cpair .runpop { position: absolute; left: 0; top: calc(100% + 8px); z-index: 30; width: 420px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-card);
  box-shadow: 0 12px 32px rgba(16, 24, 40, .16); overflow: hidden; text-align: left; }
[data-theme=dark] .cpair .runpop { box-shadow: 0 12px 32px rgba(0, 0, 0, .55); }
.cpair .runpop .rh { padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 11px; font-weight: 700;
  letter-spacing: .05em; text-transform: uppercase; color: var(--faint); }
.cpair .runpop table { width: 100%; border-collapse: collapse; font-size: 12px; }
.cpair .runpop td { padding: 6px 12px; border-bottom: 1px solid var(--row); color: var(--text-2); }
.cpair .runpop tr:last-child td { border-bottom: 0; }
.cpair .runpop td.t { font-family: var(--mono); font-size: 11.5px; color: var(--muted); white-space: nowrap; font-feature-settings: normal; }
.cpair .runpop td.m { font-family: var(--mono); font-size: 11.5px; color: var(--text); font-feature-settings: normal; }
.cpair .runpop td.r { text-align: right; white-space: nowrap; }
.cpair .runpop .ok { color: var(--green-ink); } .cpair .runpop .bad { color: var(--red); }

/* toolbar: per-side copy/download (46e) */
.cpair .ctool .sp { flex: 1 1 auto; }
.cpair .sideacts { display: inline-flex; align-items: center; gap: 6px; }
.cpair .sideacts .ctag { margin-right: 2px; }
.cpair .sideacts .btn { height: 26px; padding: 0 8px; font-size: 11.5px; }
.cpair .sideacts .btn.dl { color: var(--text-2); }

/* a row edited after the copy was made: the ORIGINAL cell carries a rule, and the word "edited" */
.cpair .crow.edited > *:nth-child(2) { box-shadow: inset 2px 0 0 var(--amber); }
.cpair .crow .ed { display: block; font-style: normal; font-size: 10.5px; font-weight: 600; color: var(--amber); margin-top: 2px; }
.cpair .cgrid.onlydiff .crow.same { display: none; }

/* the banner that replaces the grid when the transcript was swapped (46d) */
.cpair .cswap { padding: 18px 14px; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.cpair .cswap h3 { margin: 0; font-size: 14px; }
.cpair .cswap p { margin: 0; font-size: 13px; color: var(--text-2); max-width: 78ch; }
.cpair .cswap .acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 2px; }

/* progress block (reuses .cprog) */
.cpair .cprog .stop { height: 28px; }

@media (max-width: 700px) {
  .cpair .ch .ml { display: none; }
  .cpair .ch .end .pkwrap { order: -1; flex: 1 1 100%; }
  .cpair .ch .cpick .sep { display: none; }
  .cpair .ch .cpick { justify-content: space-between; }
  .cpair .ch .cpick .nm { flex: 0 1 auto; }
  .cpair .ch .cpick { max-width: none; width: 100%; justify-content: flex-start; }
  .cpair .ch .cpick .nm { flex: 1 1 auto; }
  .cpair .ch .end .btn.primary { flex: 1 1 auto; }
  .cpair .ch .end .btn[aria-label="Clean-up options"] { flex: 0 0 44px; width: 44px; padding: 0; }
  .cpair .cstrip .xtra { display: none; }
  .cpair .pkwrap .pkpop { left: 0; right: 0; width: auto; }
  .cpair .ctool { gap: 10px; }
  .cpair .ctool .seg.sm { width: 100%; }
  .cpair .ctool .seg.sm button { flex: 1; height: 34px; }
  .cpair .ctool .sp { display: none; }
  .cpair .sideacts { flex: 1 1 100%; }
  .cpair .sideacts .btn { height: 34px; flex: 1 1 auto; font-size: 12px; }
  .cpair .sideacts .ctag { min-width: 72px; justify-content: center; height: 24px; }
  .cpair .runpop { position: fixed; left: 8px; right: 8px; top: auto; bottom: 8px; width: auto; }
  .cpair .cswap .acts { width: 100%; }
  .cpair .cswap .acts .btn { flex: 1 1 auto; height: 38px; }
}
`;

  /* ---------------------------------------------------------------- sample data */
  // [start, end, original, cleaned] — the cleaned line only fixes names, terms, capitalisation and
  // punctuation, never the meaning (docs/plans/P38-PLAN.md). Sample data.
  const LINES = [
    [0.0, 5.2, "Okay, so, um — this is the Q3 planning session for the Kimam platform.", "Okay, so, um — this is the Q3 planning session for the Qimam Platform."],
    [5.6, 11.4, "Nawaf is going to walk us through the budget for the new dashboard migration.", "Nawaf Al-Harbi is going to walk us through the budget for the new dashboard migration."],
    [11.8, 17.2, "The Saudi data authority, S D A I A, needs the report before the twenty sixth.", "The Saudi Data & AI Authority (SDAIA) needs the report before the twenty sixth."],
    [17.6, 23.1, "We're talking about three point two million for the first phase, right?", "We're talking about three point two million for the first phase, right?"],
    [23.5, 29.4, "Maram said the Alinma Bank integration is blocked on the API keys.", "Maram Al-Otaibi said the Alinma Bank integration is blocked on the API keys."],
    [29.8, 35.2, "The, uh, the deadline is the twenty ninth of October, not November.", "The, uh, the deadline is the twenty ninth of October, not November."],
    [35.6, 41.0, "Abdulrahman will send the revised scope to NEOM on Sunday.", "Abdulrahman Al-Mutairi will send the revised scope to NEOM on Sunday."],
    [41.4, 47.6, "So basically the plan is we ship the beta to the Rageh bank first.", "So basically the plan is we ship the beta to Al-Rajhi Bank first."],
    [48.0, 53.8, "Qimam Platform has to stay in the same cluster until the audit closes.", "Qimam Platform has to stay in the same cluster until the audit closes."],
    [54.2, 60.0, "Let's keep the Hijri calendar integration out of this release.", "Let's keep the Hijri Calendar integration out of this release."],
    [60.4, 66.2, "I'll send the notes to the Tanfeeth program team tonight.", "I'll send the notes to the Tanfeeth program team tonight."],
    [66.6, 72.4, "Can we get the SDAIA report reviewed by legal before Thursday?", "Can we get the SDAIA report reviewed by legal before Thursday?"],
  ];
  const FILE = "planning sync.m4a";
  const AUDIO = "1 min 12 s";
  const PRODUCER = { src: "Built-in", model: "Qwen3.5-2B", at: "26 Oct, 09:42", sec: "2.4 s" };

  /* ---------------------------------------------------------------- helpers */
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const toks = (s) => s.match(/\S+\s*/g) || [];
  /** The app's fmtChip: mm:ss, no decimals (Transcript.tsx / format.ts). */
  const chip = (t) => {
    const m = Math.floor(t / 60), s = Math.floor(t % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  };
  const svg = (name, cls) => `<svg class="i${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><use href="#i-${name}"></use></svg>`;

  /** Word diff → tokens for both sides (Compare's language: del.dw.a on the original, ins.dw.b on the cleaned). */
  function diff(a, b) {
    const A = toks(a), B = toks(b);
    const n = A.length, m = B.length;
    const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const ops = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (A[i] === B[j]) { ops.push({ t: "eq", s: A[i] }); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) { ops.push({ t: "del", s: A[i++] }); }
      else { ops.push({ t: "ins", s: B[j++] }); }
    }
    while (i < n) ops.push({ t: "del", s: A[i++] });
    while (j < m) ops.push({ t: "ins", s: B[j++] });
    return ops;
  }

  const ROWS = LINES.map(([start, end, o, c], idx) => {
    const ops = diff(o, c);
    return { idx, start, o, c, ops, changed: ops.some((x) => x.t !== "eq") };
  });
  const N = ROWS.length;
  const NCH = ROWS.filter((r) => r.changed).length;
  const NWORDS = ROWS.reduce((n, r) => n + r.ops.filter((x) => x.t === "ins").length, 0);

  function words(ops, side) {
    let html = "";
    ops.forEach((op, i) => {
      if (i > 0) html += " ";
      if (op.t === "eq") html += esc(op.s);
      else if (side === "o" && op.t === "del") html += `<del class="dw a">${esc(op.s)}</del>`;
      else if (side === "c" && op.t === "ins") html += `<ins class="dw b">${esc(op.s)}</ins>`;
    });
    return html.replace(/\s+$/, "");
  }

  /* ---------------------------------------------------------------- pieces */
  const MODEL = { src: PRODUCER.src, model: PRODUCER.model };

  /** While a run is in flight the trigger names the model that run is using, not the saved choice. */
  const RUN = { src: "LM Studio", model: "qwen2.5-7b" };
  function pickerButton(extra = "") {
    const runs = S === "running" || S === "running-again";
    return (
      `<span class="pkwrap">` +
      `<button type="button" class="cpick" aria-haspopup="dialog" aria-expanded="${S === "picker"}" ` +
      `aria-label="Text model for the clean-up: ${runs ? RUN.model : MODEL.model}, ${runs ? RUN.src : MODEL.src}"${extra}>` +
      `<span class="src">${runs ? RUN.src : MODEL.src}</span><span class="sep" aria-hidden="true">·</span><span class="nm">${runs ? RUN.model : MODEL.model}</span>` +
      `${svg("chev")}</button>` +
      (S === "picker" ? pickpop() : "") +
      `</span>`
    );
  }

  function pickpop() {
    const row = (id, sub, meta, sel, off) => {
      const attrs = off
        ? `class="off" aria-disabled="true"`
        : `role="option" aria-selected="${!!sel}"`;
      const inner = off
        ? `${svg("x")}<span>${id}</span>`
        : `<span class="ck" aria-hidden="true">${sel ? "✓" : ""}</span>` +
          `<span class="t"><b><span>${id}</span>${id === "Qwen3.5-2B" ? `<i class="recbadge">suggested</i>` : ""}</b>${sub ? `<small>${sub}</small>` : ""}</span>` +
          `<span class="m">${meta}</span>`;
      return `<li ${attrs}>${inner}</li>`;
    };
    return `
    <div class="pkback on" aria-hidden="true"></div>
    <div class="pkpop" role="dialog" aria-label="Text model for this clean-up">
      <div class="sh"><b>Text model</b><button type="button" class="iconbtn" aria-label="Close">${svg("x")}</button></div>
      <div class="pks">${svg("search")}<input type="text" role="combobox" aria-expanded="true" aria-label="Search models" placeholder="Search models…" spellcheck="false"><kbd>↑↓ Enter Esc</kbd></div>
      <ul class="pkl" role="listbox" aria-label="Text models">
        <li class="grp" role="presentation">LM Studio<span class="gst">not running</span></li>
        <li class="off" aria-disabled="true">${svg("alert")}<span>Start LM Studio, then <b>↻ Refresh</b></span></li>
        <li class="grp" role="presentation">Ollama<span class="gst">not running</span></li>
        <li class="off" aria-disabled="true">${svg("alert")}<span>Start Ollama, then <b>↻ Refresh</b></span></li>
        <li class="grp" role="presentation">Built-in<span class="gst">8.0 GB VRAM · fits if Whisper is unloaded</span></li>
        ${row("Qwen3.5-2B", "on this machine · 2.0 GB", "16k", true, false)}
        ${row("Qwen3.5-4B", "not downloaded", "4.4 GB", false, true)}
        ${row("Qwen2.5-3B", "on this machine · legacy", "2.0 GB", false, false)}
        <li class="grp" role="presentation">Cloud<span class="gst">asks before every clean-up</span></li>
        ${row("deepseek-v4.1-flash", "OpenCode Go · key saved", "leaves this machine", false, false)}
      </ul>
      <div class="pkft">
        <label class="chk"><input type="checkbox"> Make it my default</label>
        <button type="button">↻ Refresh</button>
      </div>
    </div>`;
  }

  function note(tone, lead, text, actions = [], extra = "") {
    const icon = tone === "ok" ? "check" : tone === "info" ? "note" : "alert";
    const acts = actions
      .map((a) =>
        a === "dismiss"
          ? `<button type="button" class="iconbtn" aria-label="Dismiss">${svg("x")}</button>`
          : `<button type="button" class="btn sm${a.primary ? " primary" : a.danger ? " dangerfill" : ""}">${a.label}</button>`,
      )
      .join("");
    return `<div class="cunote ${tone}"${extra}>${svg(icon)}<span>${lead ? `<b>${lead}</b>` : ""}${lead && text ? " " : ""}${text || ""}</span><span class="sp"></span>${acts}</div>`;
  }

  function header() {
    let primary = "";
    if (S === "nocopy") primary = `<button type="button" class="btn sm primary">${svg("spark")}Clean up transcript</button>`;

    else if (["done", "stale-edits", "stale-filter"].includes(S))
      primary = `<button type="button" class="btn sm primary">${svg("spark")}Clean up again</button>`;

    const hasCopy = !["nocopy", "running", "failed", "empty", "notfound", "loading", "confirm-cloud"].includes(S);
    // Nothing to act on in these: no model choice, no menu.
    if (S === "empty" || S === "notfound")
      return `
    <div class="ch cmph">
      <a class="btn sm ghost" href="#/job/01P46PAIR0000000000000000" aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
      <h2>${FILE}</h2>
      <span class="note left">${AUDIO} · no transcript</span>
    </div>`;
    return `
    <div class="ch cmph">
      <a class="btn sm ghost" href="#/job/01P46PAIR0000000000000000" aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
      <h2>${FILE}</h2>
      <span class="note left">${AUDIO} · ${N} lines</span>
      <span class="end cmpacts">
        <span class="ml" aria-hidden="true">Model</span>
        ${pickerButton(S === "running" || S === "running-again" ? ` aria-disabled="true"` : "")}
        ${primary}
        ${hasCopy ? `<button type="button" class="btn sm" aria-label="Clean-up options" aria-haspopup="menu">${svg("more")}</button>` : ""}
      </span>
    </div>`;
  }

  function strip() {
    const runs = S === "runs";
    return `
    <div class="cstrip" role="status">
      <span><b>Cleaned by ${PRODUCER.src} · ${PRODUCER.model}</b> · ${PRODUCER.sec} · ${PRODUCER.at}</span>
      <span><b>${NCH}</b> of ${N} lines changed · <b>${NWORDS}</b> words</span>
      <span>no line dropped</span>
      <span class="xtra">same transcript, two versions</span>
      <span class="runs"><button type="button" aria-expanded="${runs}">2 earlier runs</button>
        ${runs ? runpop() : ""}
      </span>
    </div>`;
  }

  function runpop() {
    return `
    <div class="runpop" role="dialog" aria-label="Clean-up runs on this transcript">
      <div class="rh">Runs on this transcript</div>
      <table>
        <tr><td class="t">26 Oct, 09:42</td><td class="m">Qwen3.5-2B</td><td>Built-in</td><td class="r ok">kept · ${NCH} lines</td></tr>
        <tr><td class="t">25 Oct, 21:10</td><td class="m">qwen2.5-7b</td><td>LM Studio</td><td class="r bad">failed · no answer</td></tr>
        <tr><td class="t">24 Oct, 18:03</td><td class="m">Qwen2.5-3B</td><td>Built-in</td><td class="r">replaced</td></tr>
      </table>
    </div>`;
  }

  function tool() {
    const only = S === "onlydiff";
    return `
    <div class="ctool">
      <div class="seg sm" role="group" aria-label="Rows">
        <button type="button" aria-pressed="${!only}">All lines</button>
        <button type="button" aria-pressed="${only}">Only differences (${NCH})</button>
      </div>
      <span class="legend2"><span class="dw a">word</span> original only <span class="dw b">word</span> cleaned only</span>
      <span class="sp"></span>
      <span class="sideacts"><span class="ctag">Original</span>
        <button type="button" class="btn sm" aria-label="Copy the original text">${svg("copy")}Copy</button>
        <button type="button" class="btn sm dl" aria-label="Download the original as .txt">${svg("dl")}Download</button>
      </span>
      <span class="sideacts"><span class="ctag b">Cleaned</span>
        <button type="button" class="btn sm" aria-label="Copy the cleaned text">${svg("copy")}Copy</button>
        <button type="button" class="btn sm dl" aria-label="Download the cleaned text as .txt">${svg("dl")}Download</button>
      </span>
    </div>`;
  }

  function grid(editedRows = []) {
    const only = S === "onlydiff";
    return `
    <div class="cgrid${only ? " onlydiff" : ""}" role="table" aria-label="Original and cleaned transcripts, line by line">
      <div class="crow hd" role="row">
        <span role="columnheader" class="micro">Time</span>
        <span role="columnheader"><span class="ctag">Original</span><span class="muted">large-v3</span></span>
        <span role="columnheader"><span class="ctag b">Cleaned</span><span class="muted">${PRODUCER.model}</span></span>
      </div>
      ${ROWS.map((r, i) => {
        const ed = editedRows.includes(i);
        return `
      <div class="crow${r.changed ? "" : " same"}${ed ? " edited" : ""}" role="row">
        <span role="cell"><span class="ts">${chip(r.start)}</span>${ed ? `<span class="ed">edited</span>` : ""}</span>
        <div role="cell"><span class="clab ctag">Original</span><p dir="auto">${words(r.ops, "o")}</p></div>
        <div role="cell"><span class="clab ctag b">Cleaned</span><p dir="auto">${words(r.ops, "c")}</p></div>
      </div>`;
      }).join("")}
    </div>`;
  }

  function prog(again) {
    const back = again ? `${svg("stop")}Stop` : `${svg("stop")}Stop`;
    return `
    <div class="cprog" role="status" aria-live="polite">
      <div class="line">
        <b>Cleaning up with ${again ? "LM Studio · qwen2.5-7b" : MODEL.model}…</b>
        <span class="mono">43%</span>
        <span class="muted">3 of 7 batches</span>
        <span class="sp"></span>
        <button type="button" class="btn sm stop">${back}</button>
      </div>
      <div class="pbar" role="progressbar" aria-label="Clean-up progress" aria-valuenow="43" aria-valuemin="0" aria-valuemax="100"><i style="width:43%"></i></div>
      <p class="muted">${
        again
          ? `The copy below was made by <b>${PRODUCER.src} · ${PRODUCER.model}</b> and stays until the new one is ready.`
          : `The original transcript stays as it is; nothing is replaced until the clean-up finishes.`
      }</p>
    </div>`;
  }

  function startBlock(kind) {
    if (kind === "empty")
      return `
      <div class="cstart">
        <p>This recording has no transcript, so there is nothing to clean up.</p>
        <a class="btn sm" href="#/job/01P46PAIR0000000000000000">Back to the transcript</a>
      </div>`;
    if (kind === "failed")
      return `
      <div class="cstart">
        <p class="merr" role="alert">The clean-up failed: the text model stopped answering.</p>
        <p>The original transcript is unchanged — nothing was replaced, and exports still use it.</p>
        <span class="acts" style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn primary">${svg("restart")}Try again</button>
          <button type="button" class="btn">Change model</button>
        </span>
      </div>`;
    if (kind === "loading") return `<div class="cprog"><div class="line"><span class="spin" aria-hidden="true"></span><b>Loading the cleaned text…</b></div></div>`;
    return `
      <div class="cstart">
        <p>Cleaning up fixes names, terms, capitalisation and punctuation. It never rewrites the meaning, and the original transcript stays exactly as it is.</p>
        <p class="muted">${PRODUCER.src} · ${MODEL.model} is selected. Change it with <b>Model</b> above; the clean-up runs here on this machine.</p>
      </div>`;
  }

  function swapBanner() {
    return `
    <div class="cswap">
      <h3>The transcript was replaced.</h3>
      <p>It was replaced after this clean-up, so the copy below was written from the previous transcript (Large-v3) — by ${PRODUCER.src} · ${PRODUCER.model} on ${PRODUCER.at} — and its lines no longer line up with the one you have now. The original is safe; only the copy is out of date.</p>
      <span class="acts">
        <button type="button" class="btn primary">${svg("spark")}Clean up again</button>
      </span>
    </div>`;
  }

  function foot() {
    if (S === "nocopy" || S === "empty") return "";
    return `<div class="foot">The original transcript is never changed — a clean-up is a second copy. Copy and Download above take the side you pick; exports on the transcript page follow the Original | Cleaned switch.</div>`;
  }

  /* ---------------------------------------------------------------- the card */
  function body() {
    if (S === "notfound")
      return `
      <div class="emptycard" style="border:0">
        <div class="empty">
          <span class="fic" style="width:36px;height:36px;border-radius:9px">${svg("alert")}</span>
          <h3>Job not found</h3>
          <p>It may have been deleted. <a class="btn sm" href="#/history">Open History</a></p>
        </div>
      </div>`;
    if (S === "empty") return startBlock("empty") + foot();
    if (S === "nocopy") return startBlock("start") + foot();
    if (S === "loading") return startBlock("loading");

    let out = "";
    if (S === "failed") return startBlock("failed") + foot();

    if (S === "running") return prog(false) + foot();
    if (S === "running-again") out += prog(true);
    if (S === "stale-transcript") return swapBanner();

    out += strip();

    if (S === "confirm-reclean")
      out += note("confirm", `Clean up again with ${MODEL.model}?`, "The cleaned text is replaced. The original stays.", [
        { label: "Cancel" },
        { label: "Clean up again", primary: true },
      ]);
    else if (S === "confirm-cloud")
      out += note("ask", "Send 12 lines (905 characters) to OpenCode Go · deepseek-v4.1-flash?", "The text leaves this machine.", [
        { label: "Cancel" },
        { label: "Send and clean up", primary: true },
      ]);
    else if (S === "failed-again")
      out += note(
        "err",
        "Cleaning up with LM Studio · qwen2.5-7b failed.",
        `The copy below is still from ${PRODUCER.src} · ${PRODUCER.model}.`,
        [{ label: "Try again" }, { label: "Change model" }, "dismiss"],
      );
    else if (S === "stale-edits")
      out += note("info", "3 lines edited since this clean-up.", "The original keeps your edits; this copy is out of date.");
    else if (S === "stale-filter")
      out += note("info", "2 hidden lines were shown after this clean-up.", "The cleaned text doesn't cover them.");
    else if (S === "notready")
      out += note("err", `${PRODUCER.model} isn't on this machine any more.`, "The copy below was made with it. Pick another model, or download it in System → Wording.", [
        { label: "Choose a model" },
        "dismiss",
      ]);

    const edited = S === "stale-edits" ? [1, 4, 9] : [];
    out += tool() + grid(edited) + foot();
    return out;
  }

  /* ---------------------------------------------------------------- mount */
  const mount = () => {
    let st = document.getElementById("p46-css");
    if (!st) {
      st = document.createElement("style");
      st.id = "p46-css";
      document.head.appendChild(st);
    }
    st.textContent = CSS;
    document.body.classList.add("p46on");
    let on = document.getElementById("p46-style");
    if (!on) {
      on = document.createElement("style");
      on.id = "p46-style";
      on.textContent = "#p-transcribe{display:none!important}";
      document.head.appendChild(on);
    }
    document.querySelectorAll(".side .nav a[aria-current]").forEach((a) => a.removeAttribute("aria-current"));
    const h1 = document.querySelector(".top h1");
    const crumb = document.querySelector(".top .crumb");
    if (h1) h1.textContent = "Clean up";
    if (crumb) crumb.textContent = "/ cleaned vs original";

    let page = document.getElementById("p-cleanup");
    if (!page) {
      page = document.createElement("main");
      page.className = "page";
      page.id = "p-cleanup";
      document.querySelector(".main").appendChild(page);
    }
    page.innerHTML = `<section class="card cmp cpair" aria-labelledby="h-cleanup">${header()}${body()}</section>`;
  };

  mount();
  window.__c46mount = mount;
})();
