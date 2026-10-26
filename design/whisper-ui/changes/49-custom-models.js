/**
 * #49 — Add a custom clean-up model from a registry (design proposal, nothing built).
 *
 * Runs **on top of the approved #47 rows** (`changes/47-registry.js` must be injected first): #49 adds a
 * `Custom` optgroup, the quiet `Add model…` entry on the Model row's sub-line, and the four-step dialog.
 * The app's own modal shell is reused (`.li-back`, `.li-dlg`, `.lh`, `.lb`, `.lf`, `.li-fld`, `.li-help`,
 * `.li-err` — change 36); the confirm/looked-down-at part keeps #47's `.p47conf` language.
 *
 *   window.__D49 = { state }
 *
 *   state: "entry"          the row only: `Add model… · 3.9 GB of 24 GB used` (49g)
 *          "source"         dialog step 1 — Hugging Face / ModelScope (Coming soon)
 *          "repo"           step 2 — empty field
 *          "repo-bad"       step 2 — the id is not owner/name
 *          "repo-404"       step 2 — no public repo (404 / private / gated)
 *          "repo-file"      step 2 — the revision no longer holds the file it listed (race)
 *          "checking"       step 2 — the worker is inspecting
 *          "file"           step 3 — six files, Q4_K_M selected
 *          "file-blocked"   step 3 — too big / split / unsupported arch
 *          "licence"        step 4 — Apache-2.0, ticked, ready to add
 *          "licence-missing" step 4 — the repo names no licence
 *          "toobig"         step 4 — needs 16 GB, this card has 8.0
 *          "diskfull"       step 4 — 24 GB of 24 GB used
 *          "added-dl"       dialog closed, the new row downloads (42%)
 *          "added-done"     dialog closed, the row is ready
 *          "row-custom"     a custom model is the saved choice, installed, not loaded
 *          "row-loaded"     a custom model is loaded (Remove blocked)
 *          "row-failed"     a custom download failed its checksum
 *          "row-list"       a custom model is in the list but not on disk
 *
 * Every repo, file, size and model below is SAMPLE DATA: ModelScope does not exist in v1, the Qwen3.5 /
 * Qwen3.8 rows are illustrative, and no code exists for any of it. The card, GPU, VRAM band and the
 * Qwen2.5 rows come from the live app.
 */
(() => {
  const cfg = window.__D49 || {};
  const state = cfg.state || "entry";

  const card = document.getElementById("tmcard");
  const kv = card && card.querySelector("dl.kv.tm");
  const dd = kv && kv.children[3];
  if (!dd || !dd.querySelector("#tm-bi-model")) {
    console.log("#49: inject 47-registry.js first");
    return;
  }

  /* ------------------------------------------------------------------ data */
  const MB = (b) => Math.round((b / 1024 ** 3) * 10) / 10;
  const gb = (mb) => (mb / 1024).toFixed(1);

  // One custom model is already on disk (1.3 GB of the 24 GB budget); the flow adds a second (2.6) → 3.9.
  const CUSTOM = [
    { key: "custom-qwen35-2b-q4km-9f2c41ab", label: "Qwen3.5-2B-Q4_K_M", disk: 1_395_586_000, licence: "Apache-2.0",
      installed: true, loaded: false, estimated: 2280, arch: "qwen35", ctx: "256K" },
  ];
  const ADDING = { key: "custom-qwen35-4b-q4km-ab12cd34", label: "Qwen3.5-4B-Q4_K_M", disk: 2_740_937_888,
    licence: "Apache-2.0", estimated: 3790, arch: "qwen35", ctx: "256K", file: "Qwen3.5-4B-Q4_K_M.gguf" };
  const USED_MB = CUSTOM.reduce((n, m) => n + m.disk / 1024 / 1024, 0); // 3.9 GB

  const totalMb = 8188;

  /* ------------------------------------------------------------------ CSS */
  const CSS = `
/* ---- #49: Add model… on the Model row's sub-line (49g) ---- */
.tmodel .kv dd > .cm-facts { display: flex; gap: 10px; flex-wrap: wrap; align-items: baseline; }
.cm-facts .cm-right { margin-left: auto; display: inline-flex; align-items: baseline; gap: 5px; white-space: nowrap; }
.cm-add { border: 0; background: none; padding: 2px 0; font: 600 11.5px var(--sans); color: var(--primary); cursor: pointer;
  border-radius: var(--r-chip); }
.cm-add:hover { text-decoration: underline; text-underline-offset: 2px; }
.cm-add:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
.cm-use { font-size: 11.5px; color: var(--muted); }
/* the custom row marker + the one-line results under the row */
.cm-tag { height: 18px; padding: 0 6px; font-size: 10.5px; }
.cm-new { color: var(--green-ink); font-weight: 600; }
.cm-dl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cm-dl .pbar { flex: 1 1 180px; margin: 0; max-width: 260px; }
.cm-dl b { font-weight: 600; color: var(--text); font-size: 11.5px; }

/* ---- the dialog: the app's modal shell (change 36) + .cm-* parts ---- */
.cm-dlg .lh { gap: 8px; }
.cm-dlg .lh .cm-step { margin-left: auto; font-size: 11px; font-weight: 600; color: var(--muted);
  background: var(--inset); border: 1px solid var(--border); border-radius: var(--r-pill); padding: 2px 8px; }
.cm-dlg .lh .iconbtn + .cm-step { margin-left: auto; }
.cm-dlg .lh .cm-step + .iconbtn { margin-left: 2px; }
.cm-dlg .lh .cm-backbtn { margin-left: -6px; }
.cm-dlg .lb { min-height: 0; }
.cm-dlg .lb h4 { margin: 0 0 4px; font-size: 13.5px; font-weight: 600; }
.cm-dlg .lb p.cm-sub { margin: 0 0 12px; font-size: 12px; color: var(--muted); }

/* step 1 — source cards */
.cm-src { display: flex; gap: 11px; align-items: flex-start; padding: 12px; border: 1px solid var(--border);
  border-radius: var(--r-ctl); cursor: pointer; margin-bottom: 8px; background: var(--surface); }
.cm-src input { margin: 3px 0 0; flex: none; }
.cm-src .t { min-width: 0; }
.cm-src b { display: block; font-size: 13px; }
.cm-src small { display: block; margin-top: 2px; font-size: 11.5px; color: var(--muted); line-height: 1.4; }
.cm-src.on { border-color: var(--primary); background: var(--primary-soft); }
.cm-src.on b { color: var(--primary); }
.cm-src.off { cursor: not-allowed; background: var(--inset); }
.cm-src.off b, .cm-src.off small { color: var(--faint); }
.cm-soon { margin-left: auto; flex: none; height: 20px; padding: 0 8px; border-radius: var(--r-pill);
  background: var(--surface); border: 1px solid var(--border); font-size: 10.5px; font-weight: 700;
  letter-spacing: .04em; text-transform: uppercase; color: var(--faint); display: inline-flex; align-items: center; }

/* step 2 — repository */
.cm-dlg .li-fld[data-bad="1"] { border-color: var(--red); }
.cm-dlg .li-fld[data-bad="1"]:focus-within { box-shadow: 0 0 0 3px color-mix(in srgb, var(--red) 18%, transparent); }
.cm-checkline { display: flex; align-items: center; gap: 8px; margin-top: 10px; font-size: 12px; color: var(--muted); }

/* step 3 — the file list */
.cm-repo { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin: 0 0 10px; font-size: 12px; color: var(--muted); }
.cm-repo code { font-family: var(--mono); font-size: 11.5px; color: var(--text); }
.cm-files { display: flex; flex-direction: column; gap: 6px; }
.cm-file { display: flex; gap: 10px; align-items: flex-start; padding: 9px 11px; border: 1px solid var(--border);
  border-radius: var(--r-ctl); cursor: pointer; background: var(--surface); }
.cm-file input { margin: 4px 0 0; flex: none; }
.cm-file .t { min-width: 0; flex: 1 1 auto; }
.cm-file .nm { display: flex; align-items: baseline; gap: 7px 9px; flex-wrap: wrap; }
.cm-file .qs { display: inline-flex; align-items: baseline; gap: 7px; }
.cm-file .nm b { font: 500 12.5px var(--mono); font-feature-settings: normal; overflow-wrap: anywhere; }
.cm-file .nm .sz { font: 12px var(--mono); color: var(--muted); font-feature-settings: normal; white-space: nowrap; }
.cm-file small { display: block; margin-top: 2px; font-size: 11.5px; color: var(--muted); }
.cm-file.on { border-color: var(--primary); background: var(--primary-soft); }
.cm-file.off { cursor: not-allowed; background: var(--inset); }
.cm-file.off .nm b, .cm-file.off .nm .sz { color: var(--faint); }
.cm-file .why { color: var(--amber); font-weight: 600; }
.cm-file.off .why { color: var(--text-2); }
.cm-quant { height: 18px; padding: 0 6px; border-radius: var(--r-chip); border: 1px solid var(--border);
  background: var(--surface); font-size: 10.5px; font-weight: 700; color: var(--text-2); display: inline-flex; align-items: center; }

/* step 4 — licence and this card */
.cm-dlg .kv.cm-sum { margin: 0; }
.cm-dlg .kv.cm-sum dt { font-size: 11.5px; color: var(--muted); }
.cm-dlg .kv.cm-sum dd { font-size: 12.5px; }
.cm-dlg .kv.cm-sum dd .link { font-size: 12px; font-weight: 600; margin-left: 6px; }
.cm-tick { display: flex; gap: 9px; align-items: flex-start; margin: 12px 0 0; padding: 11px 12px;
  border: 1px solid var(--border); border-radius: var(--r-ctl); background: var(--surface); cursor: pointer; font-size: 12.5px; }
.cm-tick input { margin: 2px 0 0; flex: none; }
.cm-tick.off { background: var(--inset); color: var(--faint); cursor: not-allowed; }
.cm-err { margin-top: 12px; }

@media (max-width: 700px) {
  .tmodel .kv dd > .cm-facts { flex-direction: column; gap: 2px; }
  .cm-facts .cm-right { margin-left: 0; }
  .cm-add { min-height: 44px; padding: 0; display: inline-flex; align-items: center; }
  .cm-src { padding: 12px; }
  .cm-file { padding: 10px 11px; }
  .cm-file .qs { flex-basis: 100%; }
  .cm-file .nm b { font-size: 12px; }
  .cm-dlg .lf .btn { height: 40px; }
}`;

  const style = document.createElement("style");
  style.id = "d49css";
  style.textContent = CSS;
  document.head.appendChild(style);

  /* ------------------------------------------------------------------ row pieces */
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");

  /** Replace #47's facts line with facts + the quiet entry (49g). */
  function paintEntry(withAdded) {
    const facts = [...dd.querySelectorAll(".tmsub")].find((s) => /on disk/.test(s.textContent));
    if (!facts) return null;
    facts.classList.add("cm-facts");
    facts.innerHTML =
      `<span>${esc(facts.textContent)}</span>` +
      `<span class="cm-right"><button type="button" class="cm-add">Add model…</button>` +
      `<span class="cm-use">· ${(USED_MB / 1024 + (withAdded ? MB(ADDING.disk) : 0)).toFixed(1)} GB of 24 GB used</span></span>`;
    return facts;
  }

  /** The select gains a `Custom` group (the row labels are the file stems: no registry label exists). */
  function paintSelect(savedKey) {
    const sel = dd.querySelector("#tm-bi-model");
    if (!sel) return;
    const opt = (m) => `<option value="${m.id}">${esc(m.label)}</option>`;
    const g = document.createElement("optgroup");
    g.label = "Custom";
    // The added (and saved) custom model is only in the list once it is on disk or being downloaded.
    const rows = state.startsWith("added") || state.startsWith("row-") ? [...CUSTOM, ADDING] : CUSTOM;
    g.innerHTML = rows.map((m) => opt({ id: m.key, label: m.label })).join("");
    sel.appendChild(g);
    if (savedKey) sel.value = savedKey;
    return sel;
  }

  /** Rebuild everything except the select and the chip for a custom saved row. */
  function paintCustomRow(mode) {
    const sel = dd.querySelector("#tm-bi-model");
    [...dd.children].forEach((el) => {
      if (el === sel) return;
      if (el.classList && el.classList.contains("p47chip")) return;
      el.remove();
    });
    const chip = dd.querySelector(".p47chip");
    if (chip) {
      chip.className = "pill p47chip cm-tag";
      chip.textContent = "Custom";
    }
    const factsLine = (m) =>
      `${MB(m.disk).toFixed(1)} GB on disk · ${gb(m.estimated)} GB when loaded${m.measured ? "" : " (estimated)"} · llama.cpp · ${m.licence}`;

    if (mode === "custom" || mode === "loaded") {
      const loaded = mode === "loaded";
      const slot = loaded
        ? '<button type="button" class="btn sm">Unload</button>'
        : `<span class="tmst off"><span class="tmdot off" aria-hidden="true"></span>Not loaded</span>`;
      const rm = loaded
        ? '<button type="button" class="btn sm rmbtn" disabled>Remove from disk</button>'
        : '<button type="button" class="btn sm rmbtn">Remove from disk</button>';
      dd.insertAdjacentHTML("beforeend",
        slot + rm +
        `<span class="sub tmsub">${factsLine(ADDING)}</span>` +
        (loaded ? '<span class="sub tmsub p47lim">In memory — unload it to remove it.</span>' : ""));
    } else if (mode === "failed") {
      dd.insertAdjacentHTML("beforeend",
        '<button type="button" class="btn sm">Retry download</button>' +
        '<button type="button" class="btn sm rmbtn">Remove from list</button>' +
        `<span class="sub tmsub">${factsLine(ADDING)}</span>` +
        `<span class="merr" role="alert">Download failed — the file didn't match its checksum.</span>`);
    } else if (mode === "list") {
      dd.insertAdjacentHTML("beforeend",
        '<button type="button" class="btn sm">Download</button>' +
        '<button type="button" class="btn sm rmbtn">Remove from list</button>' +
        `<span class="sub tmsub">${MB(ADDING.disk).toFixed(1)} GB · not on disk yet · ${ADDING.licence}</span>`);
    }
  }

  /** After a successful add: the row downloads (named, because the facts describe the saved row). */
  function paintAdded(done) {
    const line = done
      ? `<span class="sub tmsub cm-new">Added — ${ADDING.label} is ready to use.</span>`
      : `<span class="sub tmsub cm-dl"><b>${ADDING.label}</b><span class="pbar" role="progressbar" aria-label="Downloading ${ADDING.label}" aria-valuenow="42" aria-valuemin="0" aria-valuemax="100"><i style="width:42%"></i></span><span>42% · 1.1 / ${MB(ADDING.disk).toFixed(1)} GB</span><span style="flex:1"></span><button type="button" class="btn sm">Cancel</button></span>`;
    const cancel = "";
    const last = [...dd.querySelectorAll(".tmsub")].pop();
    if (last) last.insertAdjacentHTML("afterend", line + cancel);
    // the usage line follows the disk
    const use = dd.querySelector(".cm-use");
    if (use) use.textContent = `· ${(USED_MB / 1024 + MB(ADDING.disk)).toFixed(1)} GB of 24 GB used`;
  }

  /* ------------------------------------------------------------------ the dialog */
  const back = (on) => on
    ? '<button type="button" class="iconbtn cm-backbtn" aria-label="Back">' +
      '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg></button>'
    : "";

  const FOOT = {
    source: ["Cancel", "Continue", false],
    repo: ["Cancel", "Continue", true],
    "repo-bad": ["Cancel", "Continue", false],
    "repo-404": ["Cancel", "Continue", false],
    "repo-file": ["Cancel", "Continue", false],
    checking: ["Cancel", "Checking…", false],
    file: ["Back", "Continue", false],
    "file-blocked": ["Back", "Continue", false],
    licence: ["Back", "Add model", false],
    "licence-missing": ["Back", "Add model", false],
    toobig: ["Back", "Add model", false],
    diskfull: ["Back", "Add model", false],
  };

  function dialog() {
    const step = state.startsWith("source") ? 1
      : state.startsWith("repo") || state === "checking" ? 2
        : state.startsWith("file") ? 3 : 4;
    const [left, right, busy] = FOOT[state] || ["Cancel", "Continue", false];
    const blocked = state === "licence-missing" || state === "toobig" || state === "diskfull";
    const sub = ["Source", "Repository", "File", "Licence"][step - 1];
    return `
  <div class="li-back" aria-hidden="true"></div>
  <div class="li-dlg cm-dlg" role="dialog" aria-modal="true" aria-labelledby="cm-h">
    <div class="lh">
      ${back(step > 1)}
      <h3 id="cm-h">Add a model</h3>
      <span class="cm-step">Step ${step} of 4 · ${sub}</span>
      <button type="button" class="iconbtn" aria-label="Close"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg></button>
    </div>
    <div class="lb">${body(step)}</div>
    <div class="lf">
      <button type="button" class="btn ghost">${left}</button>
      <span class="sp" style="flex:1"></span>
      <button type="button" class="btn primary"${busy ? ' aria-busy="true"' : ""}${blocked ? " disabled" : ""}>${right}</button>
    </div>
  </div>`;
  }

  function body(step) {
    if (step === 1)
      return `
      <h4>Where does the model come from?</h4>
      <p class="cm-sub">The worker downloads one GGUF file and keeps it beside the built-in models.</p>
      <label class="cm-src on"><input type="radio" name="cm-src" checked>
        <span class="t"><b>Hugging Face</b><small>Any public GGUF repo — unsloth, Qwen, lmstudio-community.</small></span></label>
      <label class="cm-src off"><input type="radio" name="cm-src" disabled>
        <span class="t"><b>ModelScope</b><small>A second registry, with its own CDN and licence metadata.</small></span>
        <span class="cm-soon">Coming soon</span></label>
      <p class="li-help">Only public repositories. The worker has no account and no token, so a private or gated repo cannot be fetched.</p>`;

    if (step === 2) {
      const val = state === "repo" || state === "checking" ? "" : "unsloth/Qwen3.5-4B-GGUF";
      const bad = state === "repo-bad";
      const err = state === "repo-bad"
        ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
             <span>That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF.</span></div>`
        : state === "repo-404"
          ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
             <span>Hugging Face has no public ${esc(val || "owner/name")} — it may not exist, be private, or need signing in, which this worker doesn't do.</span></div>`
          : state === "repo-file"
            ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
               <span>That file is not in the repository at this revision any more. Open the repository again.</span></div>`
            : "";
      return `
      <h4>Which repository?</h4>
      <p class="cm-sub">Paste the id from the model page URL — the part after <code>huggingface.co/</code>.</p>
      <div class="li-fld"${bad ? ' data-bad="1"' : ""}>
        <svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
        <input type="text" value="${esc(val)}" placeholder="owner/name — e.g. unsloth/Qwen3.5-4B-GGUF" aria-label="Repository" spellcheck="false"${bad ? ' aria-invalid="true"' : ""}>
      </div>
      ${err}
      <p class="li-help">Public GGUF repositories only. The repository's licence and files are read before anything is downloaded.</p>
      ${state === "checking" ? '<p class="cm-checkline"><span class="spin" aria-hidden="true"></span>Reading the repository…</p>' : ""}`;
    }

    if (step === 3) {
      const blocked = state === "file-blocked";
      const row = (o) => `
        <label class="cm-file${o.off ? " off" : o.on ? " on" : ""}"${o.off ? ' aria-disabled="true"' : ""}>
          <input type="radio" name="cm-file"${o.on ? " checked" : ""}${o.off ? " disabled" : ""}>
          <span class="t"><span class="nm"><b>${esc(o.name)}</b><span class="qs">${o.quant ? `<span class="cm-quant">${o.quant}</span>` : ""}<span class="sz">${o.size}</span></span></span>
          ${o.why ? `<small class="why">${esc(o.why)}</small>` : `<small>${esc(o.meta)}</small>`}</span>
        </label>`;
      const files = [
        { name: "Qwen3.5-4B-Q4_K_M.gguf", quant: "Q4_K_M", size: "2.6 GB", meta: "qwen35 · 256K trained context", on: true },
        { name: "Qwen3.5-4B-Q5_K_M.gguf", quant: "Q5_K_M", size: "3.1 GB", meta: "qwen35 · 256K trained context" },
        { name: "Qwen3.5-4B-Q8_0.gguf", quant: "Q8_0", size: "4.6 GB", meta: "qwen35 · 256K trained context" },
      ];
      if (blocked) {
        files.push(
          { name: "Qwen3.5-9B-BF16.gguf", quant: "BF16", size: "17.9 GB", off: true, why: "Too big for one file — the limit is 12 GB." },
          { name: "Qwen3.5-4B-Q4_K_M-00001-of-00002.gguf", quant: "Q4_K_M", size: "2.1 GB", off: true, why: "Split (multi-part) GGUFs aren't supported yet — pick a single-file quant." },
          { name: "Qwen3.8-4B-Q4_K_M.gguf", quant: "Q4_K_M", size: "2.6 GB", off: true, why: "This worker's llama.cpp does not support qwen38 — update the worker." },
        );
      } else {
        files.push({ name: "Qwen3.5-4B-BF16.gguf", quant: "BF16", size: "8.4 GB", meta: "qwen35 · 256K trained context" });
      }
      return `
      <h4>Which file?</h4>
      <p class="cm-repo"><code>unsloth/Qwen3.5-4B-GGUF</code><span>${files.length} GGUF files · sizes from Hugging Face</span></p>
      <div class="cm-files">${files.map(row).join("")}</div>
      <p class="li-help">The quant is the quality/size trade-off. Q4_K_M is the usual choice; a bigger quant costs VRAM, not speed.</p>`;
    }

    // step 4
    const missing = state === "licence-missing";
    const toobig = state === "toobig";
    const full = state === "diskfull";
    const err = missing
      ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
         <span>Hugging Face doesn't name a licence for this repository, so the model can't be added.</span></div>`
      : toobig
        ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
           <span>This model needs 16 GB VRAM — this card has 8.0 GB.</span></div>`
        : full
          ? `<div class="li-err cm-err" role="alert"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
             <span>Custom models are using 24 GB of 24 GB — remove one to add another.</span></div>`
          : "";
    const after = full ? "24 GB of 24 GB used" : "3.9 GB of 24 GB used after this model";
    return `
      <h4>Licence and this card</h4>
      <p class="cm-sub">${missing ? "No licence named" : "Apache-2.0"} · <code>unsloth/Qwen3.5-4B-GGUF</code> · Qwen3.5-4B-Q4_K_M.gguf</p>
      <dl class="kv cm-sum">
        <dt>Licence</dt><dd>${missing ? "—" : 'Apache-2.0 <a class="link" href="#" target="_blank" rel="noreferrer">View licence ↗</a>'}</dd>
        <dt>This card</dt><dd>8.0 GB VRAM · ${toobig ? "too small for this model" : "fits if Whisper is unloaded"}</dd>
        <dt>Disk</dt><dd>2.6 GB on disk · needs a first load to size</dd>
        <dt>Custom models</dt><dd>${after} used</dd>
      </dl>
      <p class="li-help cm-pin">Pinned to commit 7f3c1a2 — a later repo update won't change this model.</p>
      <label class="cm-tick${missing || toobig || full ? " off" : ""}">
        <input type="checkbox"${missing || toobig || full ? " disabled" : state === "licence" ? " checked" : ""}>
        <span>I'll use this model under its licence.</span>
      </label>
      ${err}
      <p class="li-help">The file is checked against Hugging Face's size and SHA-256 before it is used. It is kept on this machine and nothing is sent anywhere.</p>`;
  }

  /* ------------------------------------------------------------------ mount */
  paintSelect(null);

  if (state === "entry" || state === "added-dl" || state === "added-done") {
    paintEntry(state === "added-done");
    if (state === "added-dl") paintAdded(false);
    if (state === "added-done") paintAdded(true);
  } else if (state === "row-custom" || state === "row-loaded" || state === "row-failed" || state === "row-list") {
    const savedKey = ADDING.key;
    paintSelect(savedKey);
    paintCustomRow(state.replace("row-", ""));
    paintEntry(true);
  } else {
    paintEntry();
    const wrap = document.createElement("div");
    wrap.id = "d49dlg";
    wrap.innerHTML = dialog();
    document.body.appendChild(wrap);
  }

  window.__D49DONE = { state };
})();
