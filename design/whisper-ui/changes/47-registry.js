/**
 * #47 — Built-in model registry rows (design proposal, nothing built).
 *
 * Injects the proposed Model row into the REAL card (#tmcard, System → Wording) so the review sees the
 * app's own shell, tokens and classes. Reuses `.kv`, `.sel`, `.pill`, `.tmst`, `.sub.tmsub` — the only new
 * shapes are `.p47chip` (the tier chip) and `.p47lim` (the merged reason line).
 *
 *   window.__D47 = { state, models?, saved?, pill?, ctx? }
 *   state: "new"       saved qwen3.5-4b, not downloaded (chip Suggested, Download)
 *          "legacy"    saved qwen2.5-3b (installed, the daily case: chip Legacy + footnote)
 *          "nog"       legacy saved, suggested installed, nothing asks you to switch (47d = no prompt)
 *          "ask"       the rejected variant: a one-time "switch?" line under the facts (47d variant B)
 *          "one"       16 GB card: only 9B is too big (single, backend's own sentence)
 *          "old"       the worker's llama.cpp cannot load Qwen3.5 (47e)
 *          "dl"        downloading the suggested model (the action slot still works at 5 rows)
 *   47g — Context: presets + Custom (native max), owner 2026-10-26 (supersedes the fixed 44f list)
 *          "ctx"          the select with its 4th option, Custom… (nothing chosen yet)
 *          "ctxpanel"     Custom… chosen, 40K typed, fits after Whisper is unloaded, Apply on
 *          "ctxbig"       64K typed — +8.4 GB estimated, needs 10.3 GB, this card has 8.0 → Apply off
 *          "ctxrange"     300K typed — past the model's 256K maximum → Apply off
 *          "ctxmeasured"  40K applied and measured on this card (no "(estimated)")
 *          "ctx507"       the worker refused the reload at 48K (507) — the old value stays
 *
 * Every Qwen3.5 row is SAMPLE DATA (sizes from the #47 proposal); the Qwen2.5 rows and the card's own
 * numbers (GPU, 8.0 GB VRAM, Whisper) come from the live app.
 */
(() => {
  const cfg = window.__D47 || {};
  const state = cfg.state || "legacy";

  const MB = (b) => Math.round((b / 1024 ** 3) * 10) / 10;
  const gb = (mb) => (mb / 1024).toFixed(1);

  // The registry the worker publishes (owner decision 2026-10-26: **Qwen2.5 is gone**).
  // `key` · `label` · `short` (family-prefixed, because both families have a 9B) · `status` · `supported` ·
  // `size_bytes` · `loaded_mb` · `min_total_mb` · `distill` (community, English only) · `reasoning`.
  const MODELS = cfg.models || [
    { key: "3.5-2b", label: "qwen3.5-2b-instruct", short: "3.5-2B", status: "suggested", suggested: true,
      supported: true, size_bytes: 1_280_835_840, loaded_mb: 2280, min_total_mb: 6000 },
    { key: "3.5-4b", label: "qwen3.5-4b-instruct", short: "3.5-4B", status: "available", suggested: false,
      supported: true, size_bytes: 2_740_937_888, loaded_mb: 4300, min_total_mb: 6000,
      // 16K is what the card runs; a full 32K window is what makes it too big to keep Whisper resident
      cost: "~4.2 GB at 16K · ~5.8 GB at 32K — too big to keep Whisper resident." },
    { key: "3.5-9b", label: "qwen3.5-9b-instruct", short: "3.5-9B", status: "available", suggested: false,
      supported: true, size_bytes: 5_680_522_464, loaded_mb: 6700, min_total_mb: 12000 },
    { key: "3.8-4b", label: "qwen3.8-4b-distill", short: "3.8-4B", status: "available", suggested: false,
      supported: true, size_bytes: 2_740_937_888, loaded_mb: 3790, min_total_mb: 6000,
      distill: true, reasoning: true },
    { key: "3.8-9b", label: "qwen3.8-9b-distill", short: "3.8-9B", status: "available", suggested: false,
      supported: true, size_bytes: 5_680_522_464, loaded_mb: 6700, min_total_mb: 12000,
      distill: true, reasoning: true },
  ];

  // Per-state tweaks: which row is saved, what is installed, what the runtime can load.
  const PATCH = {
    pick5: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true },
    new: { saved: "3.5-2b", installed: [] },
    // The picker as it ships: nothing downloaded yet on this install.
    list: { saved: "3.5-2b", installed: [], loaded: false },
    // 3.8 rows while thinking suppression is not shipped → blocked, with the reasoning sentence.
    distill: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true },
    // The post-strip state: the same rows, now available, each with an `experimental` tag.
    "distill-ok": { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true, strip: true },
    "distill-saved": { saved: "3.8-4b", installed: ["3.8-4b"], loaded: false, strip: true },
    // Migration off Qwen2.5: the old file is kept until the new model is ready.
    migrate: { saved: "3.5-2b", installed: ["3.5-2b"], oldModel: { label: "qwen2.5-3b-instruct", mb: 2048 } },
    "migrate-dl": { saved: "3.5-2b", installed: [], oldModel: { label: "qwen2.5-3b-instruct", mb: 2048 },
      progress: { pct: 42, bytes: 537_000_000, total: 1_280_835_840 } },
    "migrate-done": { saved: "3.5-2b", installed: ["3.5-2b"], oldRemoved: true },
    twelve: { saved: "3.5-2b", installed: ["3.5-2b"], totalMb: 12288, room: true },
    old: { saved: "3.5-2b", installed: ["3.5-2b"], unsupported: ["3.5-4b", "3.5-2b", "3.5-9b", "3.8-4b", "3.8-9b"] },
    dl: { saved: "3.5-2b", installed: [], progress: { pct: 42, bytes: 537_000_000, total: 1_280_835_840 } },
    // 47f — Remove from disk (owner addition): idle → confirm → done, plus the two blocked states.
    rmidle: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: false, remove: "idle" },
    rmconfirm: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: false, remove: "confirm" },
    rmunload: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true, remove: "unload" },
    rmlocked: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true, remove: "locked" },
    rmdl: { saved: "3.5-2b", installed: [], progress: { pct: 42, bytes: 537_000_000, total: 1_280_835_840 }, remove: "download" },
    rmdone: { saved: "3.5-2b", installed: [], remove: "done" },
    // The 4B, listed and selectable with its own cost
    fourb: { saved: "3.5-4b", installed: ["3.5-4b"], loaded: false },
    suggloaded: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: true, remove: "idle" },
    // 47g: the Context states run on the 4B (256K native), installed, not loaded.
    ctxbase: { saved: "3.5-4b", installed: ["3.5-4b"], loaded: false },
    // #49 still asks for "legacy" as its base card; keep a working alias (Qwen2.5 no longer exists).
    legacy: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: false },
    nog: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: false },
    ask: { saved: "3.5-2b", installed: ["3.5-2b"], loaded: false },
  };
  const p = PATCH[state] || PATCH[String(state).startsWith("ctx") ? "ctxbase" : "legacy"];
  const strip = !!p.strip;   // thinking suppression shipped → the 3.8 rows become usable

  const rows = MODELS.map((m) => {
    const extra = (p.extra || {})[m.key] || {};
    const row = { ...m, ...extra };
    row.installed = (p.installed || []).includes(m.key);
    if (p.minTotal) row.min_total_mb = extra.min_total_mb ?? 6000;
    if ((p.unsupported || []).includes(m.key)) {
      row.supported = false;
      row.suggested = false;
      row.disabled_reason = "This worker's llama.cpp is too old for this model — rebuild the worker.";
    }
    if (row.distill && row.reasoning && !strip) {
      row.suggested = false;
      row.blocked = "reasoning";
    }
    if (row.supported === false) row.suggested = false;
    return row;
  });

  const savedKey = cfg.saved || p.saved;
  const saved = rows.find((m) => m.key === savedKey) || rows[0];
  const totalMb = cfg.totalMb || p.totalMb || 8188;

  // Chips: `Suggested` on the worker's pick, `experimental` on a community distill that is usable.
  const chip = saved.status === "suggested" && saved.suggested !== false
    ? '<span class="pill p47chip sugg">Suggested</span>'
    : saved.distill && strip
      ? '<span class="pill p47chip exp">experimental</span>'
      : "";

  const facts = `${MB(saved.size_bytes).toFixed(1)} GB on disk · ${gb(saved.loaded_mb)} GB when loaded · llama.cpp`;
  const distillNote = saved.distill ? "Community distill · English only" : "";
  const costNote = saved.cost ? saved.cost : "";
  const stripNote = saved.distill && strip
    ? "Experimental — it may write a short reasoning block before a line; the clean-up drops it."
    : "";

  // --- the reason lines: one line per cause, never one per row -------------------------------
  // 1. too big for this card (min_total_mb > the card's total, "at least N GB")
  const tooBig = rows.filter((m) => m.supported !== false && m.min_total_mb > totalMb);
  const tooBigLine = !tooBig.length ? "" : (() => {
    const need = Math.round(Math.max(...tooBig.map((m) => m.min_total_mb)) / 1000);
    const names = tooBig.map((m) => m.short);
    const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
    const verb = names.length > 1 ? "need" : "needs";
    return `Not on this card: ${list} ${verb} at least ${need} GB VRAM — this card has ${gb(totalMb)} GB.`;
  })();
  // 2. a reasoning model without a shipped strip (3.8 rows) — one sentence, once
  const reasoningBlocked = rows.some((m) => m.blocked === "reasoning") && !rows.every((m) => m.supported === false);
  const reasoningLine = reasoningBlocked
    ? "A reasoning model — it writes a thinking block before every line, so it is not usable for clean-up yet."
    : "";
  // 3. the runtime cannot load it at all
  const unsupported = rows.filter((m) => m.supported === false);
  const allDown = rows.length > 1 && rows.every((m) => m.supported === false);
  const oldNames = unsupported.map((m) => m.short);
  const oldList = oldNames.length > 1 ? `${oldNames.slice(0, -1).join(", ")} and ${oldNames[oldNames.length - 1]}` : oldNames[0];
  const oldLine = !unsupported.length ? "" : allDown
    ? "This worker's llama.cpp is too old for these models — rebuild the worker."
    : unsupported.length === 1 ? unsupported[0].disabled_reason
      : `This worker's llama.cpp is too old for ${oldList} — rebuild the worker.`;

  // --- the one action slot: status, or the action (44b) --------------------------------------
  const card = document.getElementById("tmcard");
  const kv = card && card.querySelector("dl.kv.tm");
  const dd = kv && kv.children[3];
  const prog = p.progress;
  // The live card knows whether the worker holds a model right now; keep that word rather than inventing one.
  const liveSlot = (dd && dd.querySelector(".tmst")) ? dd.querySelector(".tmst").textContent.trim() : "";
  const liveLoaded = typeof p.loaded === "boolean" ? p.loaded : liveSlot === "Loaded";
  const liveSavedKey = (dd && dd.querySelector("#tm-bi-model")) ? dd.querySelector("#tm-bi-model").value : "";
  const statusSlot = `<span class="tmst${liveLoaded ? "" : " off"}"><span class="tmdot${liveLoaded ? " ok" : " off"}" aria-hidden="true"></span>${liveLoaded ? "Loaded" : "Not loaded"}</span>`;
  const rmode = p.remove || null;
  const slot = prog
    ? '<button type="button" class="btn sm">Cancel</button>'
    : rmode === "unload"
      ? '<button type="button" class="btn sm">Unload</button>'
      : saved.installed
        ? statusSlot
        : '<button type="button" class="btn sm">Download</button>';
  const progBlock = prog
    ? `<span class="p44prog"><span class="pbar" role="progressbar" aria-label="Built-in model download" aria-valuenow="${prog.pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${prog.pct}%"></i></span><span class="sub">${prog.pct}% · ${MB(prog.bytes).toFixed(1)} / ${MB(prog.total).toFixed(1)} GB</span></span>`
    : "";

  // --- the select: one flat list in the worker's order — there is no Legacy group any more ----
  const option = (m) => {
    const off = m.supported === false || !!m.disabled_reason || m.blocked === "reasoning" || m.min_total_mb > totalMb;
    const title = m.blocked === "reasoning" ? reasoningLine : m.disabled_reason || (m.min_total_mb > totalMb ? `Needs at least ${Math.round(m.min_total_mb / 1000)} GB VRAM` : "");
    const tag = m.distill ? " · English only" : "";
    return `<option value="${m.key}"${off ? " disabled" : ""}${title ? ` title="${title}"` : ""}${m.key === savedKey ? " selected" : ""}>${m.label}${tag}</option>`;
  };

  // --- 47f · Remove from disk ----------------------------------------------------------------
  const diskGb = MB(saved.size_bytes).toFixed(1);
  const old = p.oldModel;
  const removeBtn = !rmode ? ""
    : rmode === "done" ? ""
      : rmode === "download" ? '<button type="button" class="btn sm rmbtn" disabled>Remove from disk</button>'
        : rmode === "locked" ? '<button type="button" class="btn sm rmbtn" disabled>Remove from disk</button>'
          : rmode === "unload" ? '<button type="button" class="btn sm rmbtn" disabled>Remove from disk</button>'
            : '<button type="button" class="btn sm rmbtn">Remove from disk</button>';
  const removeLine = rmode === "locked"
    ? '<span class="sub tmsub p47lim">In memory — it unloads 5 minutes after the last clean-up.</span>'
    : rmode === "download"
      ? '<span class="sub tmsub p47lim">Wait for the download to finish.</span>'
      : rmode === "unload"
        ? '<span class="sub tmsub p47lim">In memory — unload it to remove it.</span>'
        : "";
  const removeConfirm = rmode === "confirm"
    ? `<div class="confirm p47conf" role="alertdialog" aria-labelledby="p47rm">
         <p id="p47rm"><b>Remove ${saved.label.replace(/-instruct$/, "")} from disk?</b>
           <span class="sub">Frees ${diskGb} GB. Your settings and the choice stay.</span></p>
         <div class="cbtns"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm dangerfill">Remove</button></div>
       </div>`
    : "";
  const removeDone = rmode === "done"
    ? `<span class="sub tmsub p47done">Removed — ${diskGb} GB freed.</span>`
    : "";

  // --- migration off Qwen2.5 (the old file is kept until the new model is ready) --------------
  const migrateLine = old && !prog && !p.oldRemoved
    ? `<span class="sub tmsub p47keep">Your old clean-up model (${(old.mb / 1024).toFixed(1)} GB) is kept until this one is ready.</span>` +
      '<button type="button" class="btn sm rmbtn">Remove from disk</button>'
    : "";
  const migrateDlLine = prog && old
    ? `<span class="sub tmsub p47keep">Downloading ${saved.label.replace(/-instruct$/, "")}… clean-ups still use ${old.label.replace(/-instruct$/, "")}.</span>`
    : "";
  const migrateDoneLine = p.oldRemoved
    ? '<span class="sub tmsub p47done">Removed the old model — 2.0 GB freed.</span>'
    : "";

  const html =
    `<select id="tm-bi-model" class="sel">${rows.map(option).join("")}</select>` +
    chip + slot + removeBtn +
    `<span class="sub tmsub">${facts}</span>` +
    (costNote ? `<span class="sub tmsub p47cost">${costNote}</span>` : "") +
    (distillNote ? `<span class="sub tmsub p47dist">${distillNote}</span>` : "") +
    (stripNote ? `<span class="sub tmsub p47lim">${stripNote}</span>` : "") +
    migrateLine + migrateDlLine + migrateDoneLine +
    progBlock +
    removeDone +
    (tooBigLine ? `<span class="sub tmsub p47lim">${tooBigLine}</span>` : "") +
    (reasoningLine ? `<span class="sub tmsub p47lim">${reasoningLine}</span>` : "") +
    (oldLine ? `<span class="sub tmsub p47lim">${oldLine}</span>` : "") +
    removeLine + removeConfirm;

  // --- CSS: only the two shapes that do not exist yet ---------------------------------------
  const css = `
  .p47chip { height: 22px; padding: 0 8px; font-size: 11.5px; }
  .p47chip.sugg { background: var(--primary-soft); border: 1px solid var(--primary-soft-border); color: var(--primary); font-weight: 600; }
  .p47chip.exp { background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 35%, var(--border)); color: var(--amber); font-weight: 600; }
  .p47dist { color: var(--text-2); }
  .p47cost { color: var(--amber); font-weight: 600; }
  .p47keep { color: var(--text-2); }
  .tmodel .kv dd > .p47chip { flex: none; margin-left: -2px; }
  .p47ask { color: var(--text-2); }
  .p47ask .p47use { border: 0; background: none; padding: 6px 2px; font: 600 11.5px var(--sans); cursor: pointer; }
  /* 47f: the destructive secondary action — quiet at rest, red on hover/focus, never red-on-white noise. */
  .btn.sm.rmbtn { border-color: transparent; background: none; box-shadow: none; color: var(--muted); padding: 0 8px; }
  .btn.sm.rmbtn:hover:not(:disabled) { background: var(--red-soft); border-color: color-mix(in srgb, var(--red) 35%, transparent); color: var(--red); }
  .btn.sm.rmbtn:disabled { background: none; border-color: transparent; color: var(--faint); }
  .p47conf.confirm { margin: 4px 0 2px; }
  .p47conf p b { display: block; font-weight: 600; }
  .p47conf .sub { display: block; margin-top: 2px; font-size: 12px; color: var(--text-2); }
  .p47done { color: var(--green-ink); font-weight: 600; }
  @media (max-width: 700px) {
    .tmodel .kv dd > .p47chip { margin-left: 0; height: 24px; font-size: 12px; }
    .p47ask .p47use { min-height: 44px; }
    .tmodel .kv dd > .btn.rmbtn { flex: 1 0 100%; justify-content: flex-end; height: 36px; padding-right: 4px; }
    .tmodel .kv dd > .btn.rmbtn:not(:disabled) { color: var(--muted); }
    .tmodel .kv dd > .btn.rmbtn:not(:disabled):hover,
    .tmodel .kv dd > .btn.rmbtn:not(:disabled):focus-visible { color: var(--red); background: var(--red-soft); }
    .p47conf.confirm { margin: 6px 0 0; }
  }`;

  const style = document.createElement("style");
  style.id = "p47css";
  style.textContent = css;
  document.head.appendChild(style);

  if (!dd) {
    console.log("#47: no Model row");
    return;
  }
  dd.innerHTML = html;

  // The header pill follows the saved model's download state. Only when this sheet puts a **different**
  // model in the row (47a / 47a-downloading); otherwise the app's own pill is already the true one.
  const pill = card.querySelector(".ch .end .pill");
  if (pill && (savedKey !== liveSavedKey || rmode === "done")) {
    if (prog) {
      pill.className = "pill warn";
      pill.textContent = `Downloading ${prog.pct}%`;
    } else if (!saved.installed) {
      pill.className = "pill warn";
      pill.textContent = "Not downloaded";
    } else {
      pill.className = "pill ok";
      pill.innerHTML = '<span class="dot ok" aria-hidden="true"></span>Ready';
    }
  }

  // Test only exists while the saved model is installed (the app's own rule): a removed row cannot test.
  const testBtn = card.querySelector(".ch .end .btn");
  if (testBtn && !saved.installed) testBtn.disabled = true;

  /* ---------- 47g · Context: presets + Custom (native max) ---------------------------------- */
  // The worker publishes the presets with their measured KV, this model's own `native_ctx`, and the
  // measured per-token slope. A custom value is costed from that slope — never clamped, never guessed.
  function paintCtx() {
    const sel = document.getElementById("tm-bi-ctx");
    const note = document.getElementById("tm-bi-ctx-note");
    if (!sel) return;
    const CTX = {
      nativeK: 256, baseGb: 1.6, kvPerK: 0.131,
      presets: [[8192, 1.0], [16384, 2.1], [32768, 4.2]],
    };
    const gb = (v) => v.toFixed(1);
    const kv = (k) => CTX.kvPerK * k;
    const total = (k) => CTX.baseGb + kv(k);
    const FREE = 8.0; // free VRAM with Whisper unloaded, as the worker reports it

    const opts = CTX.presets.map(([n, cost]) => `<option value="${n}">${Math.round(n / 1024)}K · +${cost} GB</option>`);
    const mode = state;

    if (mode === "ctx") {
      sel.innerHTML = opts.join("") + `<option value="custom">Custom…</option>`;
      sel.value = "32768";
      return;
    }
    if (mode === "ctxmeasured") {
      sel.innerHTML =
        opts.join("") +
        `<option value="custom" selected>40K (custom) · +${gb(kv(40))} GB</option>`;
      sel.value = "custom";
      const line = document.createElement("span");
      line.className = "sub tmsub p47ctxmeas";
      line.textContent = `40K · ${gb(kv(40))} GB measured on this card.`;
      sel.insertAdjacentElement("afterend", line);
      return;
    }

    // 46K fits the estimate but still fails on the worker (507) while Whisper holds its 1.5 GB.
    const K = mode === "ctxpanel" ? 40 : mode === "ctxbig" ? 64 : mode === "ctxrange" ? 300 : 46;
    sel.innerHTML = opts.join("") + `<option value="custom" selected>Custom…</option>`;
    sel.value = "custom";

    const fits = total(K) <= FREE;
    const inRange = K >= 8 && K <= CTX.nativeK;
    const est = !inRange
      ? `<span class="p47ctx-est bad" role="alert">This model's maximum is ${CTX.nativeK}K.</span>`
      : fits
        ? `<span class="p47ctx-est">${K}K · +${gb(kv(K))} GB (estimated) · fits after Whisper is unloaded</span>`
        : `<span class="p47ctx-est bad" role="alert">${K}K · +${gb(kv(K))} GB (estimated) · needs ${gb(total(K))} GB — this card has 8.0 GB</span>`;

    const panel = document.createElement("span");
    panel.className = "p47ctx";
    panel.innerHTML =
      `<span class="p47ctx-row"><label for="p47ctx-in">Context size</label>` +
      `<span class="num-in${inRange ? "" : " bad"}"><input id="p47ctx-in" type="number" value="${K}" min="8" max="${CTX.nativeK}" aria-describedby="p47ctx-est"${inRange ? "" : ' aria-invalid="true"'}></span>` +
      `<span class="p47ctx-k">K</span>` +
      `<span class="p47ctx-max">8K to ${CTX.nativeK}K — this model's own maximum</span></span>` +
      est.replace('class="p47ctx-est"', 'class="p47ctx-est" id="p47ctx-est"').replace('class="p47ctx-est bad"', 'class="p47ctx-est bad" id="p47ctx-est"') +
      `<span class="p47ctx-acts"><button type="button" class="btn sm">Cancel</button>` +
      `<button type="button" class="btn sm primary"${inRange && fits ? "" : " disabled"}>Apply</button></span>`;
    sel.insertAdjacentElement("afterend", panel);

    if (mode === "ctx507") {
      const err = document.createElement("span");
      err.className = "merr p47ctx-err";
      err.setAttribute("role", "alert");
      err.innerHTML = `Not enough VRAM to load the clean-up model at ${K}K. Whisper holds 1.5 GB of this card's 8.0 GB.`;
      const acts = document.createElement("span");
      acts.className = "p47ctx-fix";
      acts.innerHTML = '<button type="button" class="btn sm">Turn on Unload Whisper</button><button type="button" class="btn sm">Use a smaller context</button>';
      panel.insertAdjacentElement("afterend", err);
      err.insertAdjacentElement("afterend", acts);
    }
    if (note && mode === "ctxpanel") note.textContent = "Changing the context reloads the model.";
  }

  const CTX_CSS = `
  .p47ctx { flex-basis:100%; display:flex; flex-direction:column; gap:7px; margin-top:2px; padding:10px 11px;
    border:1px solid var(--border); border-radius: var(--r-ctl); background: var(--inset); }
  .p47ctx-row { display:flex; align-items:center; gap:9px; flex-wrap:wrap; }
  .p47ctx-row label { font-size:11.5px; font-weight:600; color: var(--text-2); }
  .p47ctx .num-in input { font-family: var(--mono); font-feature-settings: normal; }
  .p47ctx .num-in.bad input { border-color: var(--red); outline: 2px solid transparent; }
  .p47ctx .num-in.bad input:focus-visible { outline-color: var(--red); }
  .p47ctx-k { margin-left:-4px; font-size:11.5px; color: var(--muted); }
  .p47ctx-max { font-size:11px; color: var(--muted); }
  .p47ctx-est { font-size:11.5px; color: var(--text-2); }
  .p47ctx-est.bad { color: var(--red); font-weight:600; }
  .p47ctx-acts { display:flex; gap:8px; justify-content:flex-end; }
  .p47ctx-meas, .p47ctxmeas { color: var(--green-ink); }
  .p47ctx-fix { flex-basis:100%; display:flex; gap:8px; flex-wrap:wrap; margin-top:-2px; }
  @media (max-width: 700px) {
    .p47ctx-acts .btn { height:36px; flex:1 1 auto; }
    .p47ctx-max { flex-basis:100%; }
    .p47ctx .num-in input { width: 84px; text-align: left; }
  }`;

  // 47g: the `Custom…` option is part of the card, so it is in the select for every state.
  (function ensureCtxOption() {
    const sel = document.getElementById("tm-bi-ctx");
    if (!sel || [...sel.options].some((o) => o.value === "custom")) return;
    const o = document.createElement("option");
    o.value = "custom";
    o.textContent = "Custom…";
    sel.appendChild(o);
  })();

  if (cfg.state && String(cfg.state).startsWith("ctx")) {
    const st = document.createElement("style");
    st.id = "p47ctxcss";
    st.textContent = CTX_CSS;
    document.head.appendChild(st);
    paintCtx();
  }

  // Facts are quoted at the 16K default so every row's "when loaded" figure is comparable.
  if (cfg.ctx !== false && !String(state).startsWith("ctx")) {
    const pin = () => {
      const el = document.getElementById("tm-bi-ctx");
      if (el && el.value !== "16384") el.value = "16384";
    };
    pin();
    setInterval(pin, 40);
  }

  // The 16 GB card of this sheet's cell 4: the This card row and the tick follow #44's `room` band
  // (44a / 44c), so the single "too big" sentence is the only thing this cell is about.
  if (state === "twelve") {
    const firstDd = kv.children[1];
    const verdict = firstDd && firstDd.querySelector(".tmsub");
    if (verdict) verdict.textContent = "12.0 GB VRAM · both models fit";
    const tick = card.querySelector(".p44tick");
    if (tick) {
      tick.classList.add("na");
      const input = tick.querySelector("input");
      if (input) {
        input.checked = false;
        input.disabled = true;
      }
      const why = tick.querySelector(".p44why");
      if (why) why.textContent = "Not needed — this card holds both models.";
    }
  }

  window.__D47DONE = { saved: saved.key, facts, tooBigLine, oldLine, chip: !!chip };
})();
