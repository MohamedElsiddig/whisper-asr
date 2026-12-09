/**
 * #93 Cohere Transcribe 2 — design prototype (injected into the live console for review captures only; never shipped).
 * window.__S52.state:
 *   m-absent   System → Models: the new row, worker lists it, not downloaded
 *   m-dl       … downloading (38 %, [sample] figures)
 *   m-inst     … installed (not loaded)
 *   p-menu-cur Transcribe → Options: the Model list drawn open, today's options (CURRENT side)
 *   p-menu-new … the list with the new option (installed)
 *   p-menu-nodl… the list with the new option greyed "· not downloaded"
 *   p-picked   … Cohere picked: closed select + the existing "Dictionary not used" note
 * Only existing classes (mrow, wsdot, p57-lic, mdl/pbar, p57-note, optgroup/option); .p93-menu only draws the native
 * list, which a screenshot can't capture open.
 */
(() => {
  const S = (window.__S52 || {}).state || "";
  const done = () => { window.__S52_APPLIED = true; };
  const ICON_DL = '<svg class="i" aria-hidden="true" focusable="false"><use href="#i-dl"></use></svg>';
  const NAME = "Cohere Transcribe 2";

  function row(status) {
    const ul = document.querySelector(".models ul.mlist");
    if (!ul) return;
    // 93-1b: on phones the long id + name truncated ("cohere-transcribe…"); wrap .mid on every row, not only :has(.ktag)
    document.head.insertAdjacentHTML("beforeend", "<style>@media (max-width:760px){.mrow .mid{flex-wrap:wrap;row-gap:4px}.mrow .mnm{white-space:nowrap}}</style>");
    ul.insertAdjacentHTML("beforeend", `<li class="mrow" data-p93="1">
      <div class="mid"><code>cohere-transcribe-2</code><span class="mnm">${NAME}</span></div>
      <span class="msz">2.3 GB</span>
      <span class="mspd">recordings · ~60× realtime<small class="p57-lic">Cohere · Apache-2.0</small></span>
      <span class="mst">${status}</span></li>`);
  }
  const ST = {
    "m-absent": `<span class="wsdot off"><span class="dot"></span>not downloaded</span><button type="button" class="btn sm">${ICON_DL}Download</button>`,
    "m-dl": `<span class="mdl" role="status" aria-live="polite"><span class="mdt mono">38% · 0.9 / 2.3 GB · 2 min left</span><span class="pbar" role="progressbar" aria-label="${NAME} download" aria-valuenow="38" aria-valuemin="0" aria-valuemax="100"><i style="width:38%"></i></span><button type="button" class="btn sm">Cancel</button></span>`,
    "m-inst": `<span class="wsdot ok"><span class="dot"></span>installed</span><button type="button" class="btn sm ghost danger" aria-label="Remove from disk — ${NAME}" title="Frees 2.3 GB">Remove from disk</button>`,
  };

  const sel = () => [...document.querySelectorAll("label.wsel")].find((l) => /Model/.test(l.querySelector(".lab")?.textContent || ""))?.querySelector("select");
  function addOption(installed) {
    const s = sel();
    if (!s) return null;
    const g = document.createElement("optgroup");
    g.label = "Recordings only";
    const o = new Option(`${NAME} (recordings)${installed ? "" : " · not downloaded"}`, "cohere");
    o.disabled = !installed;
    g.append(o);
    s.append(g);
    return s;
  }
  function drawMenu(s) {
    if (!s) return;
    const css = `.p93-menu{position:absolute;z-index:30;top:calc(100% + 4px);left:0;min-width:300px;padding:6px;border-radius:var(--r-ctl);background:var(--surface);border:1px solid var(--border-strong);box-shadow:0 8px 24px rgba(16,24,40,.16);display:flex;flex-direction:column;gap:1px;text-align:left}
.p93-menu .g{padding:6px 8px 3px;font-size:10.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--faint)}
.p93-menu .o{padding:6px 8px 6px 18px;border-radius:6px;font-size:12.5px;color:var(--text);min-height:32px;display:flex;align-items:center}
.p93-menu .o.top{padding-left:8px}
.p93-menu .o.on{background:var(--primary-soft);color:var(--primary);font-weight:600}
.p93-menu .o.off{color:var(--faint)}
.p93-menu .o.new{outline:1.5px dashed var(--primary);outline-offset:-1px}`;
    document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
    const lab = s.closest("label");
    lab.style.position = "relative";
    const items = [...s.children].map((c) => c.tagName === "OPTGROUP"
      ? `<div class="g">${c.label}</div>` + [...c.children].map((o) => `<div class="o${o.disabled ? " off" : ""}${o.value === "cohere" ? " new" : ""}${o.selected ? " on" : ""}">${o.text}</div>`).join("")
      : `<div class="o top${c.selected ? " on" : ""}">${c.text}</div>`).join("");
    lab.insertAdjacentHTML("beforeend", `<div class="p93-menu" aria-hidden="true">${items}</div>`);
    // room under the select for the drawn list
    lab.closest(".ctl2")?.style.setProperty("margin-bottom", "300px");
  }
  function picked() {
    const s = addOption(true);
    if (!s) return;
    s.value = "cohere";
    // the existing #57g note, same markup and wording pattern as Parakeet / Turbo · Arabic dialects
    const note = `<p class="p57-note" role="note"><svg class="i" aria-hidden="true" focusable="false"><use href="#i-alert"></use></svg><span id="p57-nn"><b>Dictionary not used</b> — ${NAME} can't take a word list. Pick a Whisper model if names matter.</span></p>`;
    const ctl = s.closest(".ctl2");
    const old = document.getElementById("p57-nn");
    if (old) old.closest("p").remove();
    // the real note sits between the controls and the Recording options (.ropts)
    const ropts = document.querySelector(".ropts");
    if (ropts) ropts.insertAdjacentHTML("beforebegin", note); else ctl.insertAdjacentHTML("afterend", note);
  }

  if (ST[S]) row(ST[S]);
  else if (S === "p-menu-cur") drawMenu(sel());
  else if (S === "p-menu-new") drawMenu(addOption(true));
  else if (S === "p-menu-nodl") drawMenu(addOption(false));
  else if (S === "p-picked") picked();
  done();
})();
