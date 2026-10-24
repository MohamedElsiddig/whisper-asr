/**
 * Change 43 (proposed) — "Clear all history" inside System → Storage & access → Settings.
 * Review only: not imported by the app; this is the approved markup for the build agent.
 *
 *   window.__D43 = 'idle' | 'confirm' | 'progress' | 'done' | 'error' | 'busy'
 *
 * Placement: a History block at the end of the Settings card, after the Access block, using the
 * card's own .subh / .kv / .confirm / .fbar / .perr shapes so it cannot drift from the neighbour rows.
 * The destructive button sits at the row's top-right; the block ends with 13px bottom padding.
 */
(function () {
  const st = window.__D43 || "idle";
  const card = document.querySelector("#stpanel-storage > .card");
  if (!card) return;
  const old = document.getElementById("hist-block");
  if (old) old.remove();

  let style = document.getElementById("p43-css");
  if (!style) {
    style = document.createElement("style");
    style.id = "p43-css";
    document.head.appendChild(style);
  }
  style.textContent = `
.hist{border-top:1px solid var(--border);padding-bottom:6px}
.hist .kv dd{align-items:flex-start}
.hist .histrow{display:flex;align-items:flex-start;gap:12px;width:100%}
.hist .histrow .sub{flex:1 1 auto;min-width:0;line-height:1.5}
.hist .histrow .btn{flex:none;margin-top:-2px}
.hist .hprog{padding:2px 13px 13px}
.hist .hprog .top{display:flex;align-items:baseline;gap:8px;font-size:12.5px;margin-bottom:6px}
.hist .hprog .pct{margin-left:auto;font-weight:600;font-feature-settings:"tnum" 1}
.hist .hbar{height:6px;border-radius:99px;background:var(--inset);border:1px solid var(--border);overflow:hidden}
.hist .hbar i{display:block;height:100%;background:var(--primary)}
.hist .hprog .sub{margin-top:6px;font-size:11.5px;color:var(--muted);font-feature-settings:"tnum" 1}
.hist .confirm{margin:0 13px 12px}
.hist .perr{margin:0 13px 12px}
.hist .fbar{margin:0 13px 12px}
.hist .kv dt{align-self:start}
.hist .btn[disabled]{color:var(--faint);border-color:var(--border);background:var(--inset);box-shadow:none;cursor:not-allowed}
`;

  const desc =
    "Deletes every recording, transcript and document, and clears both search indexes. " +
    "Kept: workers, settings, vocabulary, providers.";

  const row = (action) => `<dl class="kv">
    <dt>Clear all history</dt>
    <dd><div class="histrow"><span class="sub">${desc}</span>${action}</div></dd>
  </dl>`;

  const btn = (cls, text, dis) =>
    `<button type="button" class="btn sm ${cls}"${dis ? " disabled" : ""}>${text}</button>`;

  let inner = "";
  if (st === "confirm") {
    inner =
      row(btn("ghost danger", "Clear history…")) +
      `<div class="confirm" role="alertdialog" aria-labelledby="hist-t">
        <p id="hist-t">Delete all recordings, transcripts and documents? This can't be undone.
          <span class="sub" style="display:block;margin-top:2px">Search and the meaning index are cleared too. Workers, settings, vocabulary and providers stay.</span></p>
        <div class="cbtns">${btn("", "Cancel")}${btn("dangerfill", "Delete everything")}</div>
      </div>`;
  } else if (st === "progress") {
    inner =
      row(btn("ghost danger", "Clear history…", true)) +
      `<div class="hprog">
        <div class="top"><span>Deleting…</span><span class="pct">42%</span></div>
        <div class="hbar"><i style="width:42%"></i></div>
        <div class="sub">540 of 1,284 recordings · 412 transcripts · 96 documents · 3.2 GB in total</div>
      </div>`;
  } else if (st === "done") {
    inner =
      row(btn("ghost danger", "Clear history…")) +
      `<div class="fbar" role="status"><span class="msg ok">Deleted 1,284 recordings, 412 transcripts and 96 documents — 3.2 GB freed.</span></div>`;
  } else if (st === "error") {
    inner =
      row(btn("ghost danger", "Clear history…")) +
      `<div class="perr" role="alert">Stopped at 812 recordings — the documents folder is read-only. ${"Try again"} after fixing it.</div>` +
      `<div class="hprog"><div class="top"><span>Deleted so far</span><span class="pct">812</span></div><div class="hbar"><i style="width:63%"></i></div><div class="sub">812 of 1,284 recordings · transcripts and documents not touched without their recordings.</div></div>`;
  } else if (st === "busy") {
    inner = row(btn("ghost danger", "Clear history…", true)) +
      `<div class="hprog"><div class="sub">2 jobs are running. Clear history is off until they finish.</div></div>`;
  } else {
    inner = row(btn("ghost danger", "Clear history…"));
  }

  card.insertAdjacentHTML(
    "beforeend",
    `<div class="hist" id="hist-block"><div class="subh kvh">History</div>${inner}</div>`,
  );
  window.__D43_DONE = true;
})();
