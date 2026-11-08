/* #69 — Live screen updates. Design prototype only: static DOM edits injected into the BUILT pages for screenshots
 * (web/src is never edited). Every value, time and field name in a note is [sample].
 *   window.__S52 = { state: "<id>" }  then load this file; it sets window.__S52_APPLIED = true.
 * 69a — "Changed elsewhere · Reload" note (the review script makes the form dirty first, with real typing)
 *   a-settings        Settings card, dirty: note "Documents and Quiet speech have new values. Your edits are kept." · Reload
 *   a-settings-clash  same, but Audio was ALSO changed elsewhere: note names it + the Audio row says "Elsewhere: 30 days"
 *   a-settings-done   after Reload: no note, the header says "Reloaded · new values shown" (clean form)
 *   a-worker          Workers → Edit form, dirty: note "URL has a new value. Your edits are kept." · Reload
 *   a-worker-removed  the worker was removed elsewhere: amber note, Save disabled, Close
 * 69b — the live/offline indicator
 *   b-A-<s>   option A: a chip in the top bar, left of the Healthy pill        s = live | rec | off | auth | pop | long
 *   b-B-live  option B: a line in the sidebar's Endpoint box (+ the same chip in the top bar on a phone: no sidebar)
 *   b-C-live  option C: a "Live" segment joined to the Healthy pill
 */
(function () {
  const o = window.__S52 || {};
  const st = o.state || "cur";
  const INFO = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>';
  const WARN = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>';
  const CSS = `
/* ---------- 69a: the note ---------- */
.p69-chg{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;padding:6px 6px 6px 10px;border-radius:var(--r-ctl);
  background:var(--primary-soft);border:1px solid var(--primary-soft-border);font-size:12px;line-height:1.4;color:var(--text-2)}
.p69-chg > svg{width:14px;height:14px;color:var(--primary);flex:none}
.p69-chg .t{flex:1;min-width:180px}
.p69-chg .t b{color:var(--text);font-weight:600}
.p69-chg .btn{flex:none}
.p69-chg.warn{background:var(--amber-soft);border-color:color-mix(in srgb,var(--amber) 35%,var(--border))}
.p69-chg.warn > svg{color:var(--amber)}
.card > form > .p69-chg{margin:10px 13px 4px}
.wform > .p69-chg{grid-column:1/-1}
.p69-else{display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:var(--r-chip);background:var(--primary-soft);
  border:1px solid var(--primary-soft-border);color:var(--primary);font-size:11px;font-weight:600;white-space:nowrap}
@media (max-width:700px){ .p69-chg .btn{min-height:44px} .p69-chg .t{min-width:0;flex-basis:calc(100% - 30px)} .p69-chg .btn{margin-left:24px} }

/* ---------- 69b: the indicator ---------- */
.p69-live{position:relative;display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 9px 0 8px;border-radius:var(--r-pill);
  border:1px solid var(--border);background:var(--surface);color:var(--muted);font:600 12px var(--sans);white-space:nowrap;cursor:pointer;flex:none}
.p69-live::after{content:"";position:absolute;inset:-10px -4px}  /* touch target ≥ 44 px tall */
.p69-live .d{width:8px;height:8px;border-radius:50%;flex:none;box-sizing:border-box}
.p69-live[data-s=live] .d{background:var(--green)}
.p69-live[data-s=rec]{color:var(--amber);border-color:color-mix(in srgb,var(--amber) 40%,var(--border))}
.p69-live[data-s=rec] .d{border:2px solid var(--amber);border-top-color:transparent;animation:p69spin 1s linear infinite}
.p69-live[data-s=off]{color:var(--red);border-color:color-mix(in srgb,var(--red) 40%,var(--border));background:var(--red-soft)}
.p69-live[data-s=off] .d{border:2px solid var(--red);background:transparent}
.p69-live[data-s=auth]{color:var(--text-2)}
.p69-live[data-s=auth] .d{border:2px solid var(--muted);background:transparent}
@keyframes p69spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.p69-live .d{animation:none!important}}
.top .pill.p69-stale{background:var(--inset);color:var(--muted);border:1px solid var(--border)}
.top .pill.p69-stale .hint{display:inline}
@media (max-width:700px){.top .pill.p69-stale{display:none}}
.p69-pop{position:absolute;top:calc(100% + 8px);right:0;z-index:20;width:290px;white-space:normal;text-align:left;cursor:default;
  background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--r-card);box-shadow:0 8px 24px rgba(16,24,40,.14);
  padding:11px 12px 12px;color:var(--text-2);font:400 12px/1.45 var(--sans)}
.p69-pop b{display:block;color:var(--text);font-size:13px;font-weight:600;margin-bottom:3px}
.p69-pop .m{color:var(--muted);font-family:var(--mono);font-size:11px;margin-top:6px}
.p69-pop .r{display:flex;justify-content:flex-end;margin-top:9px}
.p69-wrap{position:relative;display:inline-flex}
@media (max-width:700px){
  .top .p69-live{height:28px;font-size:13px;padding:0 10px 0 9px}
  .top{gap:8px}
  .p69-pop{position:fixed;top:calc(60px + env(safe-area-inset-top,0px) + 4px);left:12px;right:12px;width:auto}
}
/* option B: the Endpoint box */
.endpoint .p69-ep{display:flex;align-items:center;gap:6px;margin-top:8px;padding-top:7px;border-top:1px solid var(--border);font-size:12px;font-weight:600;color:var(--text-2)}
.endpoint .p69-ep .d{width:8px;height:8px;border-radius:50%;background:var(--green)}
.endpoint .p69-ep span.s{font-weight:400;color:var(--muted)}
/* option C: joined to the Healthy pill */
.top .pill.p69-joined{padding-left:0;gap:0}
.p69-seg{display:inline-flex;align-items:center;gap:6px;height:100%;padding:0 9px 0 10px;margin-right:9px;border-right:1px solid color-mix(in srgb,var(--green-ink) 30%,transparent);color:var(--text-2);font-weight:600}
.p69-seg .d{width:7px;height:7px;border-radius:50%;background:var(--green)}
.top .pill.p69-joined > .dot{margin-right:6px}
`;
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.appendChild(style);
  const done = () => { window.__S52_APPLIED = true; };
  const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; };

  // ------------------------------------------------------------------ 69a
  function note({ tone = "", text, btn = "Reload", label }) {
    return el(`<div class="p69-chg ${tone}" role="status">${tone === "warn" ? WARN : INFO}<span class="t">${text}</span>
      <button type="button" class="btn sm" aria-label="${label}">${btn}</button></div>`);
  }
  const settingsForm = () => document.querySelector("#h-set")?.closest("form");
  if (st === "a-settings" || st === "a-settings-clash") {
    const f = settingsForm();
    const ch = f.querySelector(".ch");
    const text = st === "a-settings"
      ? "<b>Changed elsewhere</b> · Documents and Quiet speech have new values. Your edits are kept."
      : "<b>Changed elsewhere</b> · Audio, Documents and Quiet speech have new values. Save keeps your Audio; Reload shows theirs.";
    ch.after(note({ text, label: "Reload settings — shows the new values and discards your edits" }));
    if (st === "a-settings-clash") {
      const dd = document.querySelector("#set-audio_retention_days").closest("dd");
      dd.querySelector(".sub")?.remove();
      dd.appendChild(el('<span class="p69-else" title="The value saved elsewhere">Elsewhere: 30 days</span>'));
    }
    return done();
  }
  if (st === "a-settings-done") {
    const end = settingsForm().querySelector(".ch .end");
    end.prepend(el('<span class="smsg ok" role="status">Reloaded · new values shown</span>'));
    return done();
  }
  if (st === "a-worker" || st === "a-worker-removed") {
    const f = document.querySelector("form.wform");
    if (st === "a-worker") {
      f.prepend(note({ text: "<b>Changed elsewhere</b> · URL has a new value. Your edits are kept.", label: "Reload this worker — shows the new values and discards your edits" }));
    } else {
      f.prepend(note({ tone: "warn", btn: "Close", text: "<b>Removed elsewhere</b> · This worker was removed, so it can't be saved.", label: "Close the form" }));
      const save = [...f.querySelectorAll(".facts button")].pop();
      save.disabled = true; save.className = "btn sm"; save.textContent = "Save";
    }
    return done();
  }

  // ------------------------------------------------------------------ 69b
  const COPY = {
    live: ["Live", "Live updates on", "This page updates by itself when something changes — here, in another tab, on another device or on the Mac."],
    rec: ["Reconnecting…", "Reconnecting…", "Lost the connection to the app at 14:05. Trying again in 8 s. Anything that changes meanwhile shows up when it's back."],
    off: ["Offline", "Offline since 14:05", "Can't reach the app, so this page isn't updating and may be out of date. It keeps trying every 15 s."],
    auth: ["Signed out", "Signed out", "A password was set or changed on another device. Reload to sign in again."],
  };
  function chip(s, open) {
    const [word, title, body] = COPY[s];
    const w = el(`<span class="p69-wrap"></span>`);
    const b = el(`<button type="button" class="p69-live" data-s="${s}" aria-expanded="${open ? "true" : "false"}" aria-controls="p69-pop"
      title="${title} — ${body.replace(/"/g, "")}"><span class="d" aria-hidden="true"></span><span role="status" aria-live="polite">${word}</span></button>`);
    w.appendChild(b);
    if (open) {
      const act = s === "live" ? "" : `<div class="r"><button type="button" class="btn sm ${s === "auth" ? "primary" : ""}">${s === "auth" ? "Reload" : "Retry now"}</button></div>`;
      w.appendChild(el(`<div class="p69-pop" id="p69-pop" role="dialog" aria-label="Connection"><b>${title}</b>${body}
        <div class="m">last update 14:05:12 · [sample]</div>${act}</div>`));
    }
    return w;
  }
  const pill = document.querySelector(".top .pill[role=status]");
  const m = /^b-([ABC])-(\w+)$/.exec(st);
  if (m) {
    const [, opt, s0] = m;
    const phone = innerWidth <= 700;
    if (opt === "A" || (opt === "B" && phone)) {
      const s = s0 === "pop" ? "off" : s0 === "long" ? "rec" : s0;
      pill.before(chip(s, s0 === "pop"));
      if (s !== "live" && s !== "auth") {
        pill.classList.add("p69-stale"); pill.title = "Last known state — the page isn't updating";
        pill.querySelector(".hint")?.remove();
        pill.appendChild(el('<span class="hint">· last known</span>'));
      }
    }
    if (opt === "B") {
      document.querySelector(".endpoint")?.appendChild(el('<div class="p69-ep" role="status" title="This page updates by itself"><span class="d" aria-hidden="true"></span>Live <span class="s">· updates on</span></div>'));
    }
    if (opt === "C") {
      pill.classList.add("p69-joined");
      pill.prepend(el('<span class="p69-seg" title="Live updates on — this page updates by itself"><span class="d" aria-hidden="true"></span>Live</span>'));
    }
  }
  done();
})();
