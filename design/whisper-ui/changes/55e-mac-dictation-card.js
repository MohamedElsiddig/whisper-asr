/**
 * Change 55e (proposed) — the Dictation card on macOS, injected into the real System → This machine page.
 * Review only: this file is not imported by the app. It reuses the SHIPPED 42i classes (.dict, .drow, .kv,
 * .dict-rm, .dfoot, .pill, .btn, .sel, .chk) — the only new CSS is the permission list (.dperm).
 *
 *   window.__S52 = { state: 'ready' | 'notset' | 'perm-ok' }   (set by p52-lib's inject())
 *
 * Rules it follows: one primary in the header's .end; rows in the shared .kv; the card ends with the
 * .hint footer (no button flush on the bottom edge); colour is never the only signal (✓ / ! / – + words).
 * Sample data: the version, chords and permission states are sample values, labelled in the capture.
 */
(function () {
  const o = window.__S52 || {};
  const st = o.state || "ready";
  const host = document.getElementById("stpanel-machine");
  if (!host) { window.__S52_APPLIED = true; return; }
  const old = document.getElementById("dict-card");
  if (old) old.remove();

  const css = `
.dict .dperm{display:flex;flex-direction:column;gap:6px;width:100%}
.dict .dperm .pr{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-height:24px}
.dict .dperm .pn{font-weight:600;color:var(--text);min-width:132px}
.dict .dperm .pw{font-size:12px;color:var(--muted)}
.dict .dperm .pill svg{width:11px;height:11px;margin-right:4px;vertical-align:-1px}
.dict .kv dd .sel{max-width:240px}
@media (max-width:700px){.dict .dperm .pn{min-width:0;flex-basis:100%}.dict .kv dd .sel{max-width:none;width:100%;height:40px}}
`;
  let style = document.getElementById("p55e-css");
  if (!style) { style = document.createElement("style"); style.id = "p55e-css"; document.head.appendChild(style); }
  style.textContent = css;

  const I = {
    mic: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.4a2.8 2.8 0 0 0-2.8 2.8v5.2a2.8 2.8 0 0 0 5.6 0V6.2A2.8 2.8 0 0 0 12 3.4Z" fill="none" stroke="currentColor" stroke-width="1.9"/><path d="M5.8 11.2a6.2 6.2 0 0 0 12.4 0M12 17.6v2.8M8.8 20.4h6.4" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>',
    tick: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    warn: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.8 20.5 20h-17L12 4.8Z" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linejoin="round"/><path d="M12 10.2v3.9" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>',
    dash: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 12h12" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/></svg>',
    circle: '<svg viewBox="0 0 24 24" aria-hidden="true" style="width:12px;height:12px"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/></svg>',
  };
  const btn = (cls, t) => `<button type="button" class="btn sm ${cls || ""}">${t}</button>`;
  const row = (t, b) => `<div class="drow"><span class="dico">${I.mic}</span><div class="dtext"><div class="dt1">${t}</div><div class="sub">${b}</div></div></div>`;
  const foot = (l, r) => `<div class="hint dfoot"><span class="m">${l}</span><span class="sp"></span><span class="lks">${r || ""}</span></div>`;
  const perm = (name, tone, icon, word, why) =>
    `<div class="pr"><span class="pn">${name}</span><span class="pill ${tone}">${I[icon]}${word}</span>${why ? `<span class="pw">${why}</span>` : ""}</div>`;

  let body, chip, actions;
  if (st === "notset") {
    chip = '<span class="pill neutral">Not set up</span>';
    actions = btn("primary", "Enable dictation");
    body =
      row("Whisper Dictate", "Dictate anywhere on this Mac — press a shortcut, speak, the text is typed where you are.") +
      `<ol class="dsteps plan">
        <li class="step off"><span class="g">${I.circle}</span>Whisper Dictate app<span class="val">~/Applications</span></li>
        <li class="step off"><span class="g">${I.circle}</span>Shortcuts<span class="val">⌃⌥D · ⌃⌥T</span></li>
        <li class="step off"><span class="g">${I.circle}</span>Launch at login<span class="val">login item</span></li>
        <li class="step off"><span class="g">${I.circle}</span>Permissions<span class="val">the app asks on first start</span></li>
      </ol>` +
      foot("Nothing is downloaded — the app ships with Whisper ASR.", '<button type="button" class="link">Hide</button>');
  } else {
    const acc = st === "perm-ok"
      ? perm("Accessibility", "ok", "tick", "Allowed", "pastes at the cursor")
      : perm("Accessibility", "warn", "warn", "Not allowed", "text is copied — press ⌘V to paste");
    chip = '<span class="pill ok">Ready</span>';
    actions = btn("primary", "Open app") + btn("ghost danger", "Turn off");
    body = `
      <dl class="kv">
        <dt>Dictate</dt><dd><span class="pill model">⌃⌥D</span>${btn("", "Change")}</dd>
        <dt>Translate → English</dt><dd><span class="pill model">⌃⌥T</span>${btn("", "Change")}</dd>
        <dt><label for="p55-mode">Shortcut mode</label></dt>
        <dd><select id="p55-mode" class="sel"><option>Press to start and stop</option><option>Hold to talk</option></select>
          <span class="rowhint">Press ⌃⌥D to start, press again to stop.</span></dd>
        <dt>Permissions</dt>
        <dd><div class="dperm">
          ${perm("Microphone", "ok", "tick", "Allowed", "")}
          ${acc}
          ${perm("Input Monitoring", "neutral", "dash", "Not needed", "only for hold on a single key")}
        </div></dd>
        <dt><label for="p55-login">Launch at login</label></dt>
        <dd><span class="chk"><input id="p55-login" type="checkbox" checked><span>On</span></span><span class="sub">starts with your Mac</span></dd>
      </dl>
      <dl class="kv dict-rm">
        <dt>Uninstall</dt>
        <dd><div class="rmrow"><span class="sub">Removes the app, its login item and the two shortcuts. Your settings are kept unless you tick the box.</span>${btn("ghost danger", "Remove dictation…")}</div></dd>
      </dl>` +
      foot("Whisper Dictate 0.1.0 · running · 127.0.0.1:9000", '<button type="button" class="link">Open Privacy &amp; Security</button>');
  }

  const sec = document.createElement("section");
  sec.className = "card dict";
  sec.id = "dict-card";
  sec.setAttribute("aria-labelledby", "h-dict-55");
  sec.innerHTML = `<div class="ch"><h2 id="h-dict-55">Dictation</h2><span class="end">${chip}${actions}</span></div>${body}`;
  const first = host.firstElementChild;
  host.insertBefore(sec, first ? first.nextSibling : null);
  window.__S52_APPLIED = true;
})();
