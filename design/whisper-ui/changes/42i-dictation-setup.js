/**
 * Change 42i (proposed) — the "Dictation" setup card, injected into the real System page.
 * Review only: this file is not imported by the app. The build agent gets it as the approved markup.
 *
 *   window.__D42I = 'notset' | 'installing' | 'ready' | 'recording' | 'conflict' | 'error'
 *   window.__D42I_WHERE = 'machine' (default) | 'text'
 *
 * Rules it follows: one primary action, in the card's top-right .end; card body rows in the app's
 * .kv shape; the card ends with a .hint footer so no button sits flush on the bottom edge.
 */
(function () {
  const st = window.__D42I || "notset";
  const where = window.__D42I_WHERE || "machine";
  // In Wording the card goes into the right-hand column stack (.voc-side): that column is pinned to
  // rows 1-2, so a full-width card at the top of the panel would push the Vocabulary card off. */
  const host = where === "text" ? document.querySelector("#stpanel-text .voc-side") || document.getElementById("stpanel-text") : document.getElementById("stpanel-" + where);
  if (!host) return;
  const old = document.getElementById("dict-card");
  if (old) old.remove();

  const css = `
.dict{grid-column:1/-1}
.dict .drow{display:flex;align-items:flex-start;gap:11px;padding:11px 13px}
.dict .dico{width:30px;height:30px;border-radius:8px;background:var(--inset);border:1px solid var(--border);display:grid;place-items:center;color:var(--text-2);flex:none}
.dict .dico svg{width:16px;height:16px}
.dict .dt1{font-size:12.5px;font-weight:600;margin-bottom:1px}
.dict .sub{font-size:12px;color:var(--muted);line-height:1.45}
.dict .dsteps{display:flex;flex-direction:column;padding:2px 13px 6px}
.dict .step{display:flex;align-items:center;gap:9px;height:27px;font-size:12.5px;color:var(--muted)}
.dict .step .g{width:16px;height:16px;display:grid;place-items:center;flex:none}
.dict .step.ok{color:var(--text)}
.dict .step.ok .g{color:var(--green)}
.dict .step.now{color:var(--text);font-weight:600}
.dict .step.now .g{color:var(--primary)}
.dict .step.off{color:var(--faint)}
.dict .step.bad{color:var(--red);font-weight:600}
.dict .step .val{margin-left:auto;font-size:11.5px;color:var(--faint);font-weight:400;font-feature-settings:"tnum" 1}
.dict .spin{width:11px;height:11px;border-radius:50%;border:2px solid var(--border);border-top-color:var(--primary);display:block}
.dict .recbox{display:inline-flex;align-items:center;gap:7px;height:26px;padding:0 9px;border-radius:6px;
  border:1px dashed var(--primary);background:var(--primary-soft);color:var(--primary);font-size:11.5px;font-weight:600}
.dict .recdot{width:7px;height:7px;border-radius:50%;background:var(--primary)}
.dict .errline{font-size:12px;color:var(--red);flex-basis:100%}
.dict .hint.dfoot{display:flex;align-items:center;gap:10px;flex-wrap:wrap;border-top:1px solid var(--border);padding:9px 13px 11px}
.dict .hint.dfoot .sp{flex:1 1 auto}
.dict .hint.dfoot .link{background:none;border:0;padding:0;font:600 12px var(--sans);color:var(--primary);cursor:pointer}
.dict .hint.dfoot .m{font-size:11.5px;color:var(--faint);font-feature-settings:"tnum" 1}
.dict .reveal{display:flex;align-items:flex-start;gap:12px;padding:2px 13px 12px}
.dict .pill.model.acc{background:var(--primary-soft);border-color:var(--primary-soft-border);color:var(--primary)}
`;
  let style = document.getElementById("p42i-css");
  if (!style) {
    style = document.createElement("style");
    style.id = "p42i-css";
    document.head.appendChild(style);
  }
  style.textContent = css;

  const I = {
    mic: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.4a2.8 2.8 0 0 0-2.8 2.8v5.2a2.8 2.8 0 0 0 5.6 0V6.2A2.8 2.8 0 0 0 12 3.4Z" fill="none" stroke="currentColor" stroke-width="1.9"/><path d="M5.8 11.2a6.2 6.2 0 0 0 12.4 0M12 17.6v2.8M8.8 20.4h6.4" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>',
    tick: '<svg viewBox="0 0 24 24" aria-hidden="true" style="width:13px;height:13px"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    circle: '<svg viewBox="0 0 24 24" aria-hidden="true" style="width:12px;height:12px"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/></svg>',
    warn: '<svg viewBox="0 0 24 24" aria-hidden="true" style="width:13px;height:13px"><path d="M12 4.8 20.5 20h-17L12 4.8Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M12 10.2v3.9" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="16.9" r="1.1" fill="currentColor"/></svg>',
  };

  const chip = (tone, text) => `<span class="pill ${tone}">${text}</span>`;
  const btn = (cls, text) => `<button type="button" class="btn sm ${cls || ""}">${text}</button>`;

  const KBD = (k) => `<span class="pill model">${k}</span>`;

  const step = (state, label, value) =>
    `<div class="step ${state}"><span class="g">${
      state === "ok" ? I.tick : state === "now" ? '<span class="spin"></span>' : state === "bad" ? I.warn : I.circle
    }</span>${label}${value ? `<span class="val">${value}</span>` : ""}</div>`;

  const steps = (s) =>
    `<div class="dsteps">${[
      step(s.app, "Whisper Dictate app", s.app === "ok" ? "installed" : s.app === "now" ? "copying…" : ""),
      step(s.menu, "Application menu entry", s.menu === "ok" ? "installed" : s.menu === "bad" ? "failed" : s.menu === "now" ? "writing…" : ""),
      step(s.keys, "Shortcuts", s.keys === "ok" ? "Meta+Alt+D · Meta+Alt+T" : s.keys === "now" ? "registering…" : ""),
      step(s.run, "Start", s.run === "ok" ? "running" : s.run === "now" ? "starting…" : ""),
    ].join("")}</div>`;

  const S = {
    notset: { app: "off", menu: "off", keys: "off", run: "off" },
    installing: { app: "ok", menu: "ok", keys: "now", run: "off" },
    error: { app: "ok", menu: "bad", keys: "off", run: "off" },
  };

  const drow = (title, body, extra) =>
    `<div class="drow"><span class="dico">${I.mic}</span><div style="flex:1 1 auto;min-width:0">
      <div class="dt1">${title}</div><div class="sub">${body}</div></div>${extra || ""}</div>`;

  const footer = (left, right) =>
    `<div class="hint dfoot"><span class="m">${left}</span><span class="sp"></span>${right || ""}</div>`;

  const recRow = (label, chord, mode) => {
    if (mode === "recording")
      return `<dt>${label}</dt><dd><span class="recbox"><span class="recdot"></span>Press the keys…</span>${btn("", "Cancel")}</dd>`;
    if (mode === "apply")
      return `<dt>${label}</dt><dd>${KBD(chord).replace('class="pill model"', 'class="pill model acc"')}${btn("primary", "Apply")}${btn("", "Cancel")}<span class="sub" style="flex-basis:100%">Press Apply to save it for this app.</span></dd>`;
    if (mode === "conflict")
      return `<dt>${label}</dt><dd>${KBD(chord)}${btn("", "Change")}<span class="errline">That combination is taken by KWin — try another.</span></dd>`;
    return `<dt>${label}</dt><dd>${KBD(chord)}${btn("", "Change")}</dd>`;
  };

  const shortcutLinks = `<button type="button" class="link">Open Keyboard Settings</button><button type="button" class="link">Copy command</button>`;

  let head = "";
  let body = "";

  if (st === "notset") {
    head = chip("neutral", "Not set up") + btn("primary", "Enable dictation");
    body =
      drow(
        "Whisper Dictate",
        "Dictate anywhere on this desktop — press a shortcut, speak, the text is typed where you are.",
      ) +
      footer("Nothing is downloaded — the app ships with Whisper ASR.", '<button type="button" class="link">What gets installed</button>');
  } else if (st === "notset-open") {
    head = chip("neutral", "Not set up") + btn("primary", "Enable dictation");
    body =
      drow("Whisper Dictate", "Dictate anywhere on this desktop — press a shortcut, speak, the text is typed where you are.") +
      `<div class="dsteps">
        ${step("off", "Whisper Dictate app", "~/.local/bin")}
        ${step("off", "Application menu entry", "whisper-dictate.desktop")}
        ${step("off", "Shortcuts", "Meta+Alt+D · Meta+Alt+T")}
        ${step("off", "Autostart", "with the session")}
      </div>` +
      footer("Nothing is downloaded — the app ships with Whisper ASR.", '<button type="button" class="link">Hide</button>');
  } else if (st === "installing") {
    head = chip("warn", "Installing…");
    body =
      drow("Whisper Dictate", "Installing for this desktop. This takes a few seconds.") + steps(S.installing) +
      footer("Keep this tab open until it finishes.");
  } else if (st === "error") {
    head = chip("bad", "Error") + btn("primary", "Retry");
    body =
      drow("Whisper Dictate", "Couldn't write <code>~/.local/share/applications</code> — the folder is read-only. Nothing else was changed.") +
      steps(S.error) +
      footer("Shortcuts still work if you set them by hand.", shortcutLinks);
  } else {
    // ready / recording / conflict
    head = chip("ok", "Ready") + btn("primary", "Open app") + btn("ghost danger", "Turn off");
    body =
      `<dl class="kv">${recRow("Dictate", st === "apply" ? "Meta+Alt+Shift+D" : "Meta+Alt+D", st === "recording" ? "recording" : st === "apply" ? "apply" : st === "conflict" ? "conflict" : "")}${recRow(
        "Translate → English",
        "Meta+Alt+T",
        "",
      )}<dt>Autostart</dt><dd><span class="chk"><input type="checkbox" checked id="d-auto"><span aria-hidden="true">On</span></span><span class="sub">starts with the session</span></dd></dl>` +
      footer("Whisper Dictate 1.2 · running · 127.0.0.1:8010", shortcutLinks);
  }

  const html = `<section class="card dict" id="dict-card" aria-labelledby="h-dict">
    <div class="ch"><h2 id="h-dict">Dictation</h2><span class="end">${head}</span></div>
    ${body}
  </section>`;

  if (where === "machine") {
    const first = host.querySelector(":scope > .card");
    if (first && first.nextSibling) first.insertAdjacentHTML("afterend", html);
    else if (first) first.insertAdjacentHTML("afterend", html);
    else host.insertAdjacentHTML("afterbegin", html);
  } else {
    host.insertAdjacentHTML("afterbegin", html);
  }
  if (where === "text") document.getElementById("dict-card").style.gridColumn = "auto";
  window.__D42I_DONE = true;
})();
