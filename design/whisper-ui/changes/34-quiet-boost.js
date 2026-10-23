/**
 * #34 — Quiet / whispered speech boost (P3.8 · S2). Injected prototype, real console.
 *
 *   window.__Q = {
 *     settings: false | { mode: "auto"|"off"|"always", doc: false|true },   // System → Storage & access
 *     sampleJob: false | { chip: null|"boost"|"none"|"noisy"|"off"|"always", placement: "line"|"inline"|"stats" },
 *     hint: false | "on" | "off",                                            // recorder hint (Transcribe)
 *     live: false | "boost" | "skip"                                         // recorder-bar chip (sheet only)
 *   }
 *
 * Nothing is written to the app: no API call, no settings save, no job created.
 * The job card is SAMPLE DATA (this app has no jobs) — the markup is the shipped JobCard markup.
 */
(function () {
  const Q = Object.assign({ settings: false, sampleJob: false, hint: false, live: false }, window.__Q || {});

  const CSS = `
/* ---- #34 quiet speech ---- */
/* Chip ink: --green on --green-soft is only 4.18:1 in light, so the chip uses a darker green.
   Light #0b7a53 = 4.83:1 on --green-soft; dark --green #34d399 = 8.28:1. Neutral chip = --faint (4.86 / 5.58). */
:root { --green-ink: #0b7a53; }
[data-theme=dark] { --green-ink: #34d399; }
.qchip { display: inline-flex; align-items: center; gap: 5px; height: 19px; padding: 0 7px; border-radius: var(--r-chip);
  font-size: 11px; font-weight: 600; white-space: nowrap; background: var(--inset); color: var(--faint); border: 1px solid transparent; }
.qchip.ok { background: var(--green-soft); color: var(--green-ink); }
.qchip.warn { background: var(--amber-soft); color: var(--amber); }
.qchip .qv { font-family: var(--mono); font-feature-settings: normal; }
/* The chip is a card-level line: full width, one row under the filename, aligned with it. */
.ch.jh.q2 { flex-wrap: wrap; }
.qline { order: 10; flex: 0 0 100%; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding-left: 34px; margin: 2px 0 5px; min-width: 0; }
/* settings row */
.qwhy { display: inline-flex; align-items: center; gap: 4px; border: 0; background: none; color: var(--primary);
  font-weight: 600; font-size: 12px; padding: 4px 2px; cursor: pointer; border-radius: 4px; margin-left: auto; }
.qwhy svg.i { width: 12px; height: 12px; transition: transform .12s; }
.qwhy[aria-expanded=true] svg.i { transform: rotate(180deg); }
.qdoc { grid-column: 1 / -1; padding: 10px 13px 12px; border-bottom: 1px solid var(--row); background: var(--inset); }
.qdoc .qnums { display: flex; gap: 22px; flex-wrap: wrap; }
.qdoc .qnum b { display: block; font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; }
.qdoc .qnum .micro { font-size: 10px; }
.qdoc p { margin: 8px 0 0; font-size: 12px; color: var(--muted); max-width: 78ch; }
/* placement C demo: a sixth stat cell */
.stats.six { grid-template-columns: repeat(6, minmax(0, 1fr)); }
/* recorder hint */
.qhint { display: flex; align-items: center; gap: 8px; padding: 0 13px 11px; font-size: 12.5px; color: var(--text-2); }
.qhint > svg { color: var(--amber); flex: none; }
.qhint .sp { flex: 1; }
.qhint .iconbtn { color: var(--faint); }
/* live chip in the recorder bar */
.recq { display: inline-flex; align-items: center; gap: 6px; margin-left: 8px; }
@media (max-width: 720px) {
  .qhint { padding: 0 14px 12px; align-items: flex-start; }
  .qdoc .qnums { gap: 14px 18px; }
  .qwhy { margin-left: 0; }
}
`;

  const st = document.createElement("style");
  st.textContent = CSS;
  document.head.appendChild(st);

  const svg = (d, cls) =>
    `<svg class="i${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;

  // ---------------------------------------------------------------- System → Settings row
  if (Q.settings) {
    const mode = Q.settings.mode || "auto";
    const filler = document.querySelector("#set-filler");
    const dd0 = filler && filler.closest("dd");
    if (!dd0) console.log("!! quiet: #set-filler row not found");
    else {
      const HINT = {
        auto: "Measures each recording and boosts quiet speech only when the background is clean.",
        off: "No boost — audio is transcribed exactly as recorded.",
        always: "Boosts quiet speech even when the background is noisy (the noise gets louder too).",
      };
      const dt = document.createElement("dt");
      dt.id = "set-quiet-l";
      dt.textContent = "Quiet speech";
      const dd = document.createElement("dd");
      dd.innerHTML =
        `<div class="seg sm" role="group" aria-labelledby="set-quiet-l">` +
        ["auto", "off", "always"]
          .map((m) => `<button type="button" aria-pressed="${m === mode}">${m[0].toUpperCase() + m.slice(1)}</button>`)
          .join("") +
        `</div>` +
        `<span class="sub">${HINT[mode]}</span>` +
        `<button type="button" class="lnk qwhy" aria-expanded="${!!Q.settings.doc}">How this works${svg("m6 9 6 6 6-6", "")}</button>`;
      dd0.after(dd);
      dd0.after(dt);
      if (Q.settings.doc) {
        const doc = document.createElement("div");
        doc.className = "qdoc";
        doc.innerHTML =
          `<div class="qnums">` +
          `<div class="qnum"><div class="micro">Boost up to</div><b>+18 dB</b></div>` +
          `<div class="qnum"><div class="micro">Target level</div><b>−20 dBFS</b></div>` +
          `<div class="qnum"><div class="micro">Quiet below</div><b>−38 dBFS</b></div>` +
          `<div class="qnum"><div class="micro">Background</div><b>12 dB quieter</b></div>` +
          `</div>` +
          `<p>One gain for the whole recording, never per word. The loudest peak is kept under −1 dBFS, so nothing clips. Noisy recordings are left alone — boosting the hiss would make the transcript worse. Live measures once, after 5 s, and keeps that gain for the session.</p>`;
        dd.after(doc);
      }
      // Interactive (prototype only): switching a mode swaps the hint, like the real control would.
      dd.querySelectorAll(".seg button").forEach((b) => {
        b.addEventListener("click", () => {
          const m = b.textContent.toLowerCase();
          dd.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
          dd.querySelector(".sub").textContent = HINT[m];
        });
      });
      dd.querySelector(".qwhy").addEventListener("click", (e) => {
        e.preventDefault();
        const open = e.currentTarget.getAttribute("aria-expanded") === "true";
        e.currentTarget.setAttribute("aria-expanded", String(!open));
        const existing = dd.parentElement.querySelector(".qdoc");
        if (existing) return existing.remove();
        const doc = document.createElement("div");
        doc.className = "qdoc";
        doc.innerHTML =
          `<div class="qnums">` +
          `<div class="qnum"><div class="micro">Boost up to</div><b>+18 dB</b></div>` +
          `<div class="qnum"><div class="micro">Target level</div><b>−20 dBFS</b></div>` +
          `<div class="qnum"><div class="micro">Quiet below</div><b>−38 dBFS</b></div>` +
          `<div class="qnum"><div class="micro">Background</div><b>12 dB quieter</b></div>` +
          `</div>` +
          `<p>One gain for the whole recording, never per word. The loudest peak is kept under −1 dBFS, so nothing clips. Noisy recordings are left alone — boosting the hiss would make the transcript worse. Live measures once, after 5 s, and keeps that gain for the session.</p>`;
        dd.after(doc);
      });
    }
  }

  // ---------------------------------------------------------------- Transcribe: sample finished job
  if (Q.sampleJob) {
    const CHIP = {
      boost: ["ok", "Quiet speech boosted +12 dB", "Speech −31 dBFS → −19 dBFS · background 18 dB quieter · peak −2.1 dBFS"],
      none: ["", "Loud enough · no boost", "Speech −21 dBFS · nothing to correct"],
      noisy: ["warn", "Noisy background · not boosted", "Speech −34 dBFS but background only 7 dB quieter — boosting would raise the hiss"],
      off: ["", "Quiet speech · boost off", "Settings → Quiet speech is Off"],
      always: ["ok", "Quiet speech boosted +9 dB · noisy background", "Always mode · background 8 dB quieter · peak −1.9 dBFS"],
    };
    const chip = Q.sampleJob.chip;
    const placement = Q.sampleJob.placement || "line";
    let chipHTML = "";
    if (chip) {
      const [tone, label, title] = CHIP[chip];
      chipHTML = `<span class="qchip ${tone}" title="${title}">${label}</span>`;
    }
    const meta = `26:14.7 · Arabic (ar) · 486 segments · just now · on GPU worker · turbo`;
    const paras = [
      "Okay, so the plan for this week is the migration first, then the review on Thursday, and I will send the notes after that.",
      "The second point was about the new dashboard. We agreed to keep the three tiles and drop the fourth one until the numbers are ready.",
      "ثم ننتقل إلى جدول الاجتماع الأسبوع القادم، ونراجع النقاط المتبقية قبل الإطلاق.",
    ];
    const empty = document.querySelector(".card.emptycard");
    const card = document.createElement("section");
    card.className = "card job done";
    card.setAttribute("aria-labelledby", "h-sample");
    card.innerHTML = `
      <div class="ch jh${placement === "line" && chipHTML ? " q2" : ""}">
        <span class="fic">${svg("M5 3h9l5 5v13H5z M14 3v5h5", "")}</span>
        <div class="fname">
          <h2 class="fn" id="h-sample" title="Weekly sync.m4a">Weekly sync.m4a</h2>
          <small><span class="jst ok">✓ Done</span> · ${meta}${placement === "inline" ? " " + chipHTML : ""}</small>
        </div>
        ${placement === "line" && chipHTML ? `<div class="qline">${chipHTML}</div>` : ""}
        <div class="right"><button type="button" class="btn sm">${svg("M12 16V4 M6 10l6-6 6 6 M4 20h16", "")}Upload another</button></div>
      </div>
      <div class="stats${placement === "stats" ? " six" : ""}">
        <div><div class="micro">Audio</div><b>26:14.7</b></div>
        <div><div class="micro">Processed</div><b>1:04.2</b></div>
        <div><div class="micro">Speed</div><b>24.5<small>×</small></b></div>
        <div><div class="micro">Language</div><b>ar</b></div>
        <div><div class="micro">Segments</div><b>486</b></div>
        ${placement === "stats" && chip ? `<div><div class="micro">Quiet boost</div><b>${chip === "boost" || chip === "always" ? "+12 dB" : chip === "off" ? "Off" : chip === "noisy" ? "Noisy" : "—"}</b></div>` : ""}
      </div>
      <div class="ftext" lang="ar" dir="auto" aria-label="Full transcript">
        <p dir="auto">${paras[0]}</p>
        <p dir="auto">${paras[1]}</p>
        <p dir="auto">${paras[2]}</p>
      </div>`;
    if (empty) empty.replaceWith(card);
    else {
      const work = document.querySelector(".work .col");
      if (work) work.appendChild(card);
      else console.log("!! quiet: no place for the sample job");
    }
  }

  // ---------------------------------------------------------------- Transcribe: recorder hint
  if (Q.hint) {
    const newCard = document.querySelector("#p-transcribe .card.newcard");
    if (!newCard) console.log("!! quiet: New transcription card not found");
    else {
      const off = Q.hint === "off";
      const hint = document.createElement("div");
      hint.className = "qhint";
      hint.setAttribute("role", "status");
      hint.innerHTML =
        svg("M12 9v4 M12 17h.01 M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z", "") +
        `<span class="sp">That recording was quiet — ${off ? "quiet speech boost is off, so it is transcribed as recorded." : "it will be boosted before transcription."}</span>` +
        (off ? `<button type="button" class="lnk">Turn it on</button>` : "") +
        `<button type="button" class="iconbtn" aria-label="Dismiss">${svg("M6 6l12 12M18 6L6 18", "")}</button>`;
      // Inside the recorder card's footer: it is the recording this line is about, and it keeps its
      // place when the page re-renders (a sibling of the React-managed cards does not).
      newCard.appendChild(hint);
    }
  }

  // ---------------------------------------------------------------- recorder bar chip (demo)
  if (Q.live) {
    const bot = document.querySelector(".rec-bot");
    if (bot) {
      const tone = Q.live === "boost" ? "ok" : "warn";
      const label = Q.live === "boost" ? "Quiet boost +12 dB" : "Quiet boost skipped · noisy";
      const el = document.createElement("span");
      el.className = "recq";
      el.innerHTML = `<span class="qchip ${tone}" title="Measured once after 5 s · locked for this session">${label}</span>`;
      bot.querySelector(".acts")?.before(el) || bot.appendChild(el);
    }
  }

  window.__Q34_APPLIED = true;
})();
