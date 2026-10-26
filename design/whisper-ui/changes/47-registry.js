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
 *
 * Every Qwen3.5 row is SAMPLE DATA (sizes from the #47 proposal); the Qwen2.5 rows and the card's own
 * numbers (GPU, 8.0 GB VRAM, Whisper) come from the live app.
 */
(() => {
  const cfg = window.__D47 || {};
  const state = cfg.state || "legacy";

  const MB = (b) => Math.round((b / 1024 ** 3) * 10) / 10;
  const gb = (mb) => (mb / 1024).toFixed(1);

  // The registry the worker would publish: `key`, `label`, `short`, `group`, `status`, `suggested`,
  // `supported`, `min_total_mb`, `size_bytes`, `loaded_mb`, `installed`, `disabled_reason`.
  const MODELS = cfg.models || [
    { key: "3.5-4b", label: "qwen3.5-4b-instruct", short: "4B", group: "current", status: "suggested", suggested: true,
      supported: true, size_bytes: 2_740_937_888, loaded_mb: 3790, min_total_mb: 6000, installed: false },
    { key: "3.5-2b", label: "qwen3.5-2b-instruct", short: "2B", group: "current", status: "available", suggested: false,
      supported: true, size_bytes: 1_280_835_840, loaded_mb: 2280, min_total_mb: 6000, installed: false },
    { key: "3.5-9b", label: "qwen3.5-9b-instruct", short: "9B", group: "current", status: "available", suggested: false,
      supported: true, size_bytes: 5_680_522_464, loaded_mb: 6700, min_total_mb: 16000, installed: false,
      disabled_reason: "9B needs 16 GB VRAM — this card has 8.0 GB." },
    { key: "2.5-3b", label: "qwen2.5-3b-instruct", short: "3B", group: "legacy", status: "legacy", suggested: false,
      supported: true, size_bytes: 2_104_932_768, loaded_mb: 3212, min_total_mb: 6000, installed: true },
    { key: "2.5-7b", label: "qwen2.5-7b-instruct", short: "7B", group: "legacy", status: "legacy", suggested: false,
      supported: true, size_bytes: 4_683_073_632, loaded_mb: 6350, min_total_mb: 16000, installed: false,
      disabled_reason: "7B needs 16 GB VRAM — this card has 8.0 GB." },
  ];

  // Per-state tweaks: which row is saved, what is installed, what the runtime can load.
  const PATCH = {
    new: { saved: "3.5-4b", installed: [] },
    legacy: { saved: "2.5-3b", installed: ["2.5-3b"] },
    nog: { saved: "2.5-3b", installed: ["2.5-3b", "3.5-4b"] },
    ask: { saved: "2.5-3b", installed: ["2.5-3b", "3.5-4b"] },
    twelve: { saved: "2.5-3b", installed: ["2.5-3b"], totalMb: 12288, room: true },
    old: { saved: "2.5-3b", installed: ["2.5-3b"], unsupported: ["3.5-4b", "3.5-2b", "3.5-9b"] },
    dl: { saved: "3.5-4b", installed: [], progress: { pct: 42, bytes: 1_151_194_112, total: 2_740_937_888 } },
    // 47f — Remove from disk (owner addition): idle → confirm → done, plus the two blocked states.
    rmidle: { saved: "2.5-3b", installed: ["2.5-3b"], loaded: false, remove: "idle" },
    rmconfirm: { saved: "2.5-3b", installed: ["2.5-3b"], loaded: false, remove: "confirm" },
    rmunload: { saved: "2.5-3b", installed: ["2.5-3b"], loaded: true, remove: "unload" },
    rmlocked: { saved: "2.5-3b", installed: ["2.5-3b"], loaded: true, remove: "locked" },
    rmdl: { saved: "3.5-4b", installed: [], progress: { pct: 42, bytes: 1_151_194_112, total: 2_740_937_888 }, remove: "download" },
    rmdone: { saved: "2.5-3b", installed: [], remove: "done" },
    suggloaded: { saved: "3.5-4b", installed: ["3.5-4b"], loaded: true, remove: "idle" },
  };
  const p = PATCH[state] || PATCH.legacy;

  const rows = MODELS.map((m) => {
    const extra = (p.extra || {})[m.key] || {};
    const row = { ...m, ...extra };
    row.installed = (p.installed || []).includes(m.key);
    if (p.minTotal && row.size_bytes && row.key !== "2.5-3b") {
      // 16 GB card: everything below 16 GB becomes usable.
      row.min_total_mb = extra.min_total_mb ?? 6000;
      if (!extra.disabled_reason && m.disabled_reason) row.disabled_reason = null;
    }
    if ((p.unsupported || []).includes(m.key)) {
      row.supported = false;
      row.suggested = false;
      row.disabled_reason = "This worker's llama.cpp is too old for this model — rebuild the worker.";
    }
    if (row.supported === false) row.suggested = false;
    return row;
  });

  const savedKey = cfg.saved || p.saved;
  const saved = rows.find((m) => m.key === savedKey) || rows[0];
  const totalMb = cfg.totalMb || p.totalMb || 8188;

  const chip = saved.status === "suggested" ? '<span class="pill p47chip sugg">Suggested</span>'
    : saved.status === "legacy" ? '<span class="pill p47chip leg">Legacy</span>' : "";

  const facts = `${MB(saved.size_bytes).toFixed(1)} GB on disk · ${gb(saved.loaded_mb)} GB when loaded · llama.cpp`;
  const legacyNote = saved.status === "legacy" ? "Still works — kept for older installs." : "";
  const askNote = state === "ask" && saved.status === "legacy"
    ? 'A newer model is available for this card. <button type="button" class="link p47use">Use qwen3.5-4b</button>'
    : "";

  // --- the reason lines: one line per cause, never one per row -------------------------------
  const tooBig = rows.filter((m) => m.supported !== false && m.disabled_reason);
  const tooBigNeed = tooBig.length ? Math.round(Math.min(...tooBig.map((m) => m.min_total_mb)) / 1000) : null;
  const tooBigLine = !tooBig.length ? "" : tooBig.length === 1
    ? tooBig[0].disabled_reason
    : `Not on this card: ${tooBig.map((m) => m.short).join(" and ")} need ${tooBigNeed} GB VRAM — this card has ${gb(totalMb)} GB.`;
  const unsupported = rows.filter((m) => m.supported === false);
  // The whole Current group failing is the common case (an older llama.cpp): say "the Qwen3.5 models".
  const currentRows = rows.filter((m) => m.group === "current");
  const allCurrentDown = currentRows.length > 1 && currentRows.every((m) => m.supported === false);
  const oldNames = unsupported.map((m) => m.short);
  const oldList = oldNames.length > 1 ? `${oldNames.slice(0, -1).join(", ")} and ${oldNames[oldNames.length - 1]}` : oldNames[0];
  const oldLine = !unsupported.length ? "" : allCurrentDown
    ? "This worker's llama.cpp is too old for the Qwen3.5 models — rebuild the worker."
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
      // 47f variant A (drawn for comparison): the loaded row's slot becomes the one action that unblocks Remove.
      ? '<button type="button" class="btn sm">Unload</button>'
      : saved.installed
        ? statusSlot
        : '<button type="button" class="btn sm">Download</button>';
  const progBlock = prog
    ? `<span class="p44prog"><span class="pbar" role="progressbar" aria-label="Built-in model download" aria-valuenow="${prog.pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${prog.pct}%"></i></span><span class="sub">${prog.pct}% · ${MB(prog.bytes).toFixed(1)} / ${MB(prog.total).toFixed(1)} GB</span></span>`
    : "";

  // --- the select: two optgroups, suggested row first, disabled rows kept and greyed ---------
  const option = (m) => {
    const off = m.supported === false || !!m.disabled_reason;
    return `<option value="${m.key}"${off ? " disabled" : ""}${off ? ` title="${m.disabled_reason}"` : ""}${m.key === savedKey ? " selected" : ""}>${m.label}</option>`;
  };
  const group = (id, label) => {
    const g = rows.filter((m) => m.group === id);
    return g.length ? `<optgroup label="${label}">${g.map(option).join("")}</optgroup>` : "";
  };

  // --- 47f · Remove from disk (owner addition) ------------------------------------------------
  // One destructive secondary action on the row, only while the model is on disk and nothing holds it.
  const diskGb = MB(saved.size_bytes).toFixed(1);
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

  const html =
    `<select id="tm-bi-model" class="sel">${group("current", "Current")}${group("legacy", "Legacy")}</select>` +
    chip + slot + removeBtn +
    `<span class="sub tmsub">${facts}</span>` +
    (legacyNote ? `<span class="sub tmsub">${legacyNote}</span>` : "") +
    (askNote ? `<span class="sub tmsub p47ask">${askNote}</span>` : "") +
    progBlock +
    removeDone +
    (tooBigLine ? `<span class="sub tmsub p47lim">${tooBigLine}</span>` : "") +
    (oldLine ? `<span class="sub tmsub p47lim">${oldLine}</span>` : "") +
    removeLine + removeConfirm;

  // --- CSS: only the two shapes that do not exist yet ---------------------------------------
  const css = `
  .p47chip { height: 22px; padding: 0 8px; font-size: 11.5px; }
  .p47chip.sugg { background: var(--primary-soft); border: 1px solid var(--primary-soft-border); color: var(--primary); font-weight: 600; }
  .p47chip.leg { background: var(--inset); border: 1px solid var(--border); color: var(--text-2); font-weight: 600; }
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

  // Facts are quoted at the 16K default so every row's "when loaded" figure is comparable.
  if (cfg.ctx !== false) {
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
