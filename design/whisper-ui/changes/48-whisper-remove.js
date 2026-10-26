/**
 * #48 — Whisper model rows: "Remove from disk" (design proposal; the backend route does not exist yet).
 *
 * Injects into the REAL Models list (System → Workers & models → Worker card): the row's action slot at the
 * right of the status pill, a full-width confirm/reason/result line inside the row, and the list-level lines
 * (a running job, the Mac's LM Studio folder). Reuses `.mrow/.mst/.wsdot/.tag/.btn/.confirm/.sub`.
 *
 *   window.__D48 = { state }
 *   state: "idle" | "resident" | "transcribing" | "downloading" | "mac" | "confirm" | "removed" | "empty"
 *
 * The two rows, their sizes and this worker are real (turbo 1.6 GB / large-v3 3.1 GB, both installed);
 * "resident", "transcribing", "downloading", "removed" and "mac" are simulated card states.
 */
(() => {
  const cfg = window.__D48 || {};
  const state = cfg.state || "idle";
  const list = document.querySelector(".models");
  if (!list) {
    console.log("#48: no .models");
    return;
  }
  const rows = [...list.querySelectorAll(".mrow")];
  if (!rows.length) {
    console.log("#48: no rows");
    return;
  }

  const css = `
  .models .rmbtn.btn { border-color: transparent; background: none; box-shadow: none; color: var(--muted); padding: 0 8px; }
  .models .rmbtn.btn:not(:disabled) { color: var(--text-2); }
  .models .rmbtn.btn:hover:not(:disabled) { background: var(--red-soft); border-color: color-mix(in srgb, var(--red) 35%, transparent); color: var(--red); }
  .models .rmbtn.btn:disabled { background: var(--inset); border-color: var(--border); color: var(--faint); opacity: 1; }
  .models .rmline { grid-column: 1 / -1; font-size: 11.5px; color: var(--muted); }
  .models .rmline.done { color: var(--green-ink); font-weight: 600; }
  .models .rmconf.confirm { grid-column: 1 / -1; margin: 2px 0 0; }
  .models .rmconf p b { display: block; font-weight: 600; }
  .models .rmconf .sub { display: block; margin-top: 2px; font-size: 12px; color: var(--text-2); }
  .models .rmblock { display: flex; align-items: center; gap: 8px; margin: 0 0 8px; padding: 8px 10px; border-radius: var(--r-ctl);
    background: var(--inset); border: 1px solid var(--border); font-size: 12px; color: var(--text-2); }
  .models .rmblock > svg { flex: none; color: var(--muted); }
  .models .mh2 .rmmac { color: var(--muted); }
  @media (max-width: 1900px) {
    /* The two-line row gives .mspd order 3 and .mst order 4; the new lines follow them, never lead. */
    .models .rmline { order: 5; }
    .models .rmconf.confirm { order: 7; }
  }
  @media (max-width: 700px) {
    .models .rmbtn.btn { height: 36px; }
    .models .rmconf.confirm { margin: 4px 0 0; }
  }`;
  const style = document.createElement("style");
  style.id = "p48css";
  style.textContent = css;
  document.head.appendChild(style);

  // What each row is doing in this state.
  const rowState = (name) => {
    if (state === "resident" && /turbo/.test(name)) return "resident";
    if (state === "downloading" && /turbo/.test(name)) return "downloading";
    if (state === "confirm" && /turbo/.test(name)) return "confirm";
    if (state === "removed" && /turbo/.test(name)) return "removed";
    if (state === "empty") return "removed";
    return "installed";
  };
  const busyList = state === "transcribing";
  const mac = state === "mac";

  const gb = (txt) => (txt || "").trim(); // the row's own size text — exactly what the row already shows

  rows.forEach((row) => {
    const name = (row.querySelector(".mid code") || {}).textContent || "";
    const size = gb((row.querySelector(".msz") || {}).textContent);
    const st = rowState(name);
    const mst = row.querySelector(".mst");
    if (!mst) return;

    if (st === "removed") {
      mst.innerHTML = '<span class="wsdot off"><span class="dot"></span>not downloaded</span>' +
        '<button type="button" class="btn sm"><svg class="i" aria-hidden="true"><use href="#i-dl"/></svg>Download</button>';
      const line = document.createElement("span");
      line.className = "rmline done";
      line.textContent = `Removed — ${size} freed.`;
      row.appendChild(line);
      return;
    }

    if (mac) return; // the Mac row keeps today's status only: the list header says where to remove it

    // The action slot: at the right of the status pill, after the tags, on every installed row.
    const reason = busyList
      ? "transcribing"
      : st === "resident" ? "resident"
        : st === "downloading" ? "downloading" : null;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn sm rmbtn";
    btn.textContent = "Remove from disk";
    btn.disabled = !!reason;
    if (reason === "resident") btn.title = "In use — it unloads after 5 minutes idle.";
    if (reason === "downloading") btn.title = "Wait for the download to finish.";
    mst.appendChild(btn);

    if (reason === "resident" || reason === "downloading") {
      const line = document.createElement("span");
      line.className = "rmline";
      line.textContent = reason === "resident"
        ? "In use — it unloads after 5 minutes idle."
        : "Wait for the download to finish.";
      row.appendChild(line);
    }

    if (st === "confirm") {
      const conf = document.createElement("div");
      conf.className = "confirm rmconf";
      conf.setAttribute("role", "alertdialog");
      conf.setAttribute("aria-labelledby", "p48rm");
      conf.innerHTML =
        `<p id="p48rm"><b>Remove whisper-${/turbo/.test(name) ? "large-v3-turbo" : name} from disk?</b>` +
        `<span class="sub">Frees ${size}. Recordings and transcripts are not touched.</span></p>` +
        '<div class="cbtns"><button type="button" class="btn sm">Cancel</button>' +
        '<button type="button" class="btn sm dangerfill">Remove</button></div>';
      row.appendChild(conf);
    }
  });

  // A running job blocks every row once, not once per row.
  if (busyList) {
    const block = document.createElement("div");
    block.className = "rmblock";
    block.setAttribute("role", "status");
    block.innerHTML =
      '<svg class="i" aria-hidden="true"><use href="#i-alert"/></svg>' +
      "<span>The GPU is transcribing — models can't be removed until the job finishes.</span>";
    list.querySelector(".mlist").after(block);
  }

  // The Mac has no delete route: one muted line above the rows, no dead buttons.
  if (mac) {
    const head = list.querySelector(".mh2");
    const line = document.createElement("span");
    line.className = "fold rmmac";
    line.textContent = "Managed by LM Studio — remove it there.";
    head.appendChild(line);
  }

  window.__D48DONE = { state, rows: rows.length };
})();
