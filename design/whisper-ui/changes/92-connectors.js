/**
 * #92 Connectors + note templates — DESIGN PROTOTYPE injected into the live console for review captures.
 * Not production code (see mockups/p92-connectors-spec.md). Reuses the Cloud AI providers list (.prov/.prow/.kst/.tres),
 * the Share dialog (.li-dlg.nd-dlg/.nd-row/.nd-ck), .spstrip, .btn, .seg, .sel, Switch (.lswitch) and the Notes tile .kv.
 *
 * window.__S92 = { chg, state, base84 }
 *   "tile"  92-1  System → Connections → Connectors      state: list | testing | empty | add_slack | add_bad | edit_github | remove
 *   "send"  92-2  Send button + dialog on a note          state: slack | issues | sending | partial | failed | done | done_slack | none
 *   "sent"  92-2  Sent log under Your notes (+ Send button)
 *   "tpl"   92-3  template chips on an empty Your notes   state: chips | applied | drafting ; base84: draw the approved #84 strip
 *   "tplset" 92-3 Notes tile → Templates row             state: list | edit
 * All names, repos, ids, hints and links are [sample]; never a real token or webhook URL.
 */
(function () {
  const S = window.__S92 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;
  const css = `
    .p92-sw { justify-self: start; }
    .prow .p92-tg { font-size: 12px; color: var(--text-2); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .prow .p92-tg small { display: block; font-size: 11px; color: var(--faint); }
    .pedit .p92-hint { flex-basis: 100%; font-size: 12px; color: var(--muted); }
    .pedit .p92-hint.bad { color: var(--red); font-weight: 500; }
    .p92-repos { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .p92-repos .nt-chip { height: 26px; font-family: var(--mono); }
    .p92-repos .nt-chip button { all: unset; cursor: pointer; color: var(--muted); padding: 0 2px; }
    .p92-del { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0 13px 12px 64px; padding: 8px 12px; border-radius: var(--r-ctl); background: var(--red-soft); border: 1px solid color-mix(in srgb, var(--red) 30%, var(--border)); font-size: 12.5px; }
    .p92-del .end { margin-left: auto; display: flex; gap: 8px; }
    .nd-dlg .p92-pv { margin: 0; min-height: 0; height: 200px; font: 13px/1.55 var(--mono); }
    .p92-cnt { justify-self: end; font-size: 11.5px; color: var(--faint); margin-top: -6px; }
    .p92-out { color: var(--text-2); font-weight: 500; }
    .p92-out svg.i { color: var(--amber); }
    .p92-is { display: grid; gap: 6px; }
    .p92-is .nd-ck { align-items: center; padding: 0; }
    .p92-is .field { flex: 1; min-width: 0; display: flex; }
    .p92-is .field input { height: 30px; flex: 1; width: auto; min-width: 0; }
    .p92-is .sub { margin-inline-start: 26px; font-size: 11.5px; color: var(--faint); }
    .p92-res { display: grid; gap: 2px; margin: 4px 0 0; padding: 0; list-style: none; }
    .p92-res a { font-weight: 600; }
    .spstrip.p92 > span:not(.end) { min-width: 0; }
    .spstrip.p92 .end { margin-left: auto; display: flex; gap: 8px; }
    .p92-sent { max-width: 1180px; }
    .p92-sent h4 { margin: 0 0 6px; font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .05em; color: var(--faint); }
    .p92-sent ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 4px; font-size: 12.5px; color: var(--text-2); }
    .p92-sent .nt-sub { margin-inline-start: 6px; }
    .p92-sent a { font-weight: 600; margin-inline-start: 6px; }
    .p92-tpl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; max-width: 1180px; }
    .p92-tpl .micro { margin-inline-end: 4px; }
    .p92-tpl .p92-ed { margin-left: auto; font-size: 12px; font-weight: 600; }
    .p92-tl { list-style: none; margin: 0 0 8px; padding: 0; display: grid; gap: 0; border: 1px solid var(--border); border-radius: var(--r-ctl); }
    .p92-tl li { display: flex; align-items: center; gap: 10px; padding: 7px 10px; border-bottom: 1px solid var(--row); font-size: 12.5px; }
    .p92-tl li:last-child { border-bottom: 0; }
    .p92-tl li b { min-width: 84px; }
    .p92-tl li .nt-sub { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .p92-tl li.editing { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; background: color-mix(in srgb, var(--primary-soft) 45%, transparent); }
    .p92-tl li.editing .nd-ta { min-height: 150px; font: 12.5px/1.6 var(--mono); }
    .p92-tl .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .p92-tl .row .sp { flex: 1; }
    @media (max-width: 700px) {
      .p92-del { margin-left: 13px; } .prow .p92-tg { white-space: normal; }
      .p92-tpl .btn { height: 40px; }
      .p92-tpl .micro { flex-basis: 100%; }
      .p92-tpl .p92-ed { margin-left: 0; flex-basis: 100%; }
      .nb .p92-send .bt { display: none; }
      .p92-is .field input { height: 40px; }
      .nd-dlg .p92-pv { height: 220px; }
      .p92-tl li { flex-wrap: wrap; } .p92-tl li .nt-sub { flex-basis: 100%; order: 3; white-space: normal; }
      .p92-tl .btn { height: 40px; }
    }`;
  document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
  const sw = (on, id) => `<button type="button" role="switch" class="lswitch p92-sw${on ? " on" : ""}" aria-checked="${on}" aria-label="${id} on"><span class="ltrack" aria-hidden="true"><i></i></span><span class="lstate" aria-hidden="true">${on ? "On" : "Off"}</span></button>`;
  const strip = (cls, icon, text, act = "") => `<div class="spstrip p92 ${cls}" role="${cls.includes("bad") ? "alert" : "status"}">${icon}<span>${text}</span>${act ? `<span class="end">${act}</span>` : ""}</div>`;

  /* ---------- 92-1 Connectors tile ---------- */
  if (S.chg === "tile") {
    const st = S.state || "list";
    const nav = $("#stpanel-connections .sysd-nav");
    nav.querySelectorAll(".sysd-t").forEach((b) => b.removeAttribute("aria-current"));
    const on = st === "empty" ? null : st === "add_slack" || st === "add_bad" ? "0 on" : "2 on";
    nav.insertAdjacentHTML("beforeend", `<button type="button" class="sysd-t" aria-current="true" aria-controls="sysd-connectors"><b><span class="sysd-tn">Connectors</span><span class="schip ${on && on !== "0 on" ? "ok" : "off"}">${on ? on : "None"}</span></b><small>${on ? "Slack · GitHub · Linear" : "send notes to Slack or issues"}</small></button>`);
    $("#stpanel-connections .sysd-main").querySelectorAll(".sysd-sec").forEach((s) => (s.hidden = true));
    const row = (o) => `<li class="${o.editing ? "editing" : ""}"><div class="prow">
        <div class="pname"><span class="pic" aria-hidden="true">${o.pic}</span><div><b>${o.label}</b><small>${o.kind}</small></div></div>
        ${o.hint ? `<span class="kst on"><span class="dot"></span>${o.what} saved <code>${o.hint}</code></span>` : `<span class="kst off"><span class="dot"></span>no ${o.what}</span>`}
        <div class="p92-tg">${o.tg}<small>${o.tgs}</small></div>
        ${sw(o.on, o.label)}
        <div class="ptest"><button type="button" class="btn sm"${o.hint ? "" : " disabled"}>${o.testing ? `<span class="spin" aria-hidden="true"></span>` : ""}Test</button><span aria-live="polite">${o.res}</span></div>
        <div class="pacts"><button type="button" class="btn sm ghost" aria-expanded="${!!o.editing}"${o.editing ? ' style="color:var(--primary)"' : ""}>Edit</button><button type="button" class="btn sm ghost danger">Remove</button></div>
      </div>${o.extra || ""}</li>`;
    const slack = (x = {}) => row({ pic: "SL", label: "Team updates", kind: "Slack · incoming webhook", what: "webhook", hint: "••••x7Qa", tg: "#team-updates", tgs: "the channel is fixed by the webhook", on: true,
      res: x.testing ? `<span class="tres none">testing…</span>` : `<span class="tres ok" title="Slack answered no_text: the webhook is live and nothing was posted">✓ ok · nothing posted</span>`, ...x });
    const gh = (x = {}) => row({ pic: "GH", label: "Work repos", kind: "GitHub · fine-grained token", what: "token", hint: "••••9fK2", tg: "acme/console, acme/worker", tgs: "2 repos · label from-notes", on: true,
      res: `<span class="tres ok" title="Both repos found with issues on. Write access is only proven by the first send.">✓ 2 repos found</span>`, ...x });
    const lin = (x = {}) => row({ pic: "LN", label: "Linear", kind: "Linear · personal API key", what: "key", hint: "••••Lm4d", tg: "ENG · Engineering", tgs: "team picked after Test", on: false,
      res: `<span class="tres bad" title="Linear answered 401">✗ key rejected</span>`, ...x });
    const addBtn = `<li class="padd"><button type="button" class="btn sm addbtn" aria-haspopup="menu"><span aria-hidden="true">+</span>Add connector ▾</button></li>`;
    let body;
    if (st === "empty") {
      body = `<div class="sempty"><div class="ic">${ic("ext")}</div><h3>No connectors yet</h3><p>Send a note's summary to a Slack channel, or turn its to-dos into GitHub or Linear issues. Nothing is sent until you press Send on a note.</p>
        <p class="nb-add"><button type="button" class="btn">+ Slack webhook</button><button type="button" class="btn">+ GitHub</button><button type="button" class="btn">+ Linear</button></p></div>`;
    } else if (st === "add_slack" || st === "add_bad") {
      const bad = st === "add_bad";
      body = `<ul class="prov">${row({ pic: "SL", label: "Slack", kind: "Slack · incoming webhook", what: "webhook", hint: null, tg: "—", tgs: "set by the webhook", on: false, res: `<span class="tres none">add the webhook first</span>`, editing: true,
        extra: `<div class="pedit"><label class="field narrow"><span class="sr">Label</span><input value="Team updates" placeholder="Label"></label>
          <span class="lab">Webhook URL</span><label class="field"><span class="sr">Slack webhook URL</span><input type="${bad ? "text" : "password"}" value="${bad ? "https://example.com/hooks/T000/B000/XXXX" : "https://hooks.slack.com/services/T000/B000/XXXXXXXX"}" aria-invalid="${bad}" spellcheck="false"><button type="button" class="show" aria-pressed="${bad}">${bad ? "Hide" : "Show"}</button></label>
          <button type="button" class="btn sm primary"${bad ? " disabled" : ""}>Save</button><button type="button" class="btn sm">Cancel</button>
          <span class="p92-hint${bad ? " bad" : ""}" role="${bad ? "alert" : "status"}">${bad ? "That isn't a Slack webhook — it must start with https://hooks.slack.com/services/" : "Slack → Apps → Incoming Webhooks → Add to a channel, then paste the URL. The URL is the secret: anyone with it can post there."}</span></div>` })}${gh()}${lin()}</ul>`;
    } else if (st === "edit_github") {
      body = `<ul class="prov">${slack()}${gh({ editing: true, extra: `<div class="pedit">
          <span class="lab">New token</span><label class="field"><span class="sr">GitHub token</span><input type="password" value="" placeholder="github_pat_… (leave empty to keep ••••9fK2)" spellcheck="false"><button type="button" class="show" aria-pressed="false">Show</button></label>
          <span class="p92-hint">Fine-grained token · Only select repositories · Issues: read &amp; write. Nothing else is needed.</span>
          <span class="lab">Repos</span><span class="p92-repos"><span class="nt-chip">acme/console <button type="button" aria-label="Remove acme/console">×</button></span><span class="nt-chip">acme/worker <button type="button" aria-label="Remove acme/worker">×</button></span>
          <label class="field narrow"><span class="sr">Add a repo</span><input placeholder="owner/repo" spellcheck="false"></label></span>
          <span class="lab">Label</span><label class="field narrow"><span class="sr">Issue label</span><input value="from-notes"></label>
          <button type="button" class="btn sm primary">Save</button><button type="button" class="btn sm">Cancel</button>
          <span class="p92-hint">Up to 10 repos. Send refuses any repo not listed here.</span></div>` })}${lin()}</ul>`;
    } else if (st === "remove") {
      body = `<ul class="prov">${slack({ extra: `<div class="p92-del" role="alert"><span><b>Remove Team updates?</b> The webhook is deleted from this app. Slack keeps it — remove it there too if it leaked.</span><span class="end"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary danger" style="background:var(--red);border-color:var(--red);color:#fff">Remove</button></span></div>` })}${gh()}${lin()}</ul>`;
    } else {
      body = `<ul class="prov">${slack({ testing: st === "testing" })}${gh()}${lin()}${addBtn}</ul>`;
    }
    $("#stpanel-connections .sysd-main").insertAdjacentHTML("beforeend", `<div class="sysd-sec" id="sysd-connectors"><section class="card" aria-labelledby="h-conn" style="grid-column:1/-1">
      <div class="ch"><h2 id="h-conn">Connectors</h2><span class="note left">send a note to Slack, GitHub or Linear — only when you press Send</span></div>
      ${body}
      <div class="foot">Secrets stay in the app's local volume and are never shown again in full. Test never posts. A note leaves this machine only from its Send dialog, after you see exactly what goes.</div>
    </section></div>`);
  }

  /* ---------- 92-2 Send button, dialog, Sent log ---------- */
  if (S.chg === "send" || S.chg === "sent") {
    const share = [...document.querySelectorAll(".nb .end .btn")].find((b) => b.textContent.trim() === "Share");
    share.insertAdjacentHTML("afterend", `<button type="button" class="btn sm p92-send" aria-haspopup="dialog">${ic("ext")}<span class="bt">Send</span></button>`);
    if (S.chg === "send") $(".p92-send").setAttribute("aria-label", "Send to Slack, GitHub or Linear");
  }
  if (S.chg === "sent") {
    $(".ne-wrap").insertAdjacentHTML("beforeend", `<section class="p92-sent" aria-label="Sent from this note"><h4>Sent</h4><ul>
      <li>${ic("check")} Slack · Team updates <span class="nt-sub">summary + 3 next steps · today 14:02</span></li>
      <li>${ic("check")} GitHub · acme/console <span class="nt-sub">2 issues · today 14:05</span><a href="#">#142 ↗</a><a href="#">#143 ↗</a></li>
      <li style="color:var(--amber-ink, var(--text-2))">${ic("alert")} Linear · ENG <span class="nt-sub">1 of 2 issues · 1 failed · yesterday 17:40</span><a href="#">ENG-88 ↗</a></li>
    </ul></section>`);
  }
  if (S.chg === "send") {
    const st = S.state || "slack";
    const issues = ["issues", "partial", "done"].includes(st) || st === "sending_issues";
    const busy = st === "sending" || st === "sending_issues";
    const dis = busy || ["done", "done_slack", "partial"].includes(st) ? " disabled" : "";
    const msg = `*Q4 launch sync* · 16 Nov
Ship on the 24th. Audio is kept 7 days, transcripts 30 days.

*Next steps*
• Brent — update the changelog before the 24th
• Sam — move the worker to the GPU box
• Me — send the retention numbers by Thursday`;
    const items = [["Send Brent the retention numbers by Thursday", "14:20", true], ["Record a second voice sample for This is me", "31:40", false], ["Book the GPU box for Friday's test run", "47:02", true]];
    const to = issues
      ? `<div class="nd-row"><span class="lab" id="p92-to">To</span><span style="display:flex;gap:8px;flex-wrap:wrap"><select class="sel" aria-labelledby="p92-to"${dis}><option>Work repos · GitHub</option></select><select class="sel" aria-label="Repo"${dis}><option>acme/console</option><option>acme/worker</option></select></span></div>
         <div class="nd-row"><span class="lab" id="p92-from">From</span><span class="seg" role="group" aria-labelledby="p92-from"><button type="button" aria-pressed="true"${dis}>My to-dos · 3</button><button type="button" aria-pressed="false"${dis}>Next steps · 3</button></span></div>`
      : `<div class="nd-row"><span class="lab" id="p92-to">To</span><select class="sel" aria-labelledby="p92-to" style="justify-self:start"${dis}><option>Team updates · Slack #team-updates</option><option>Work repos · GitHub</option><option disabled>Linear · off</option></select></div>
         <div class="nd-row"><span class="lab" id="p92-wh">What</span><span class="seg" role="group" aria-labelledby="p92-wh"><button type="button" aria-pressed="true"${dis}>Summary + next steps</button><button type="button" aria-pressed="false"${dis}>My to-dos · 3</button></span></div>`;
    const pv = issues
      ? `<div class="nd-row al-start" role="group" aria-labelledby="p92-is"><span class="lab" id="p92-is">Issues</span><div class="p92-is">
          ${items.map(([t, ts, on], i) => `<div><label class="nd-ck"><input type="checkbox"${on ? " checked" : ""}${dis} aria-label="Create issue ${i + 1}"><span class="field"><input value="${t}" aria-label="Issue ${i + 1} title"${dis}></span></label><div class="sub">body: this to-do · [${ts}] · note “Q4 launch sync”</div></div>`).join("")}
         </div></div>`
      : `<div class="nd-row al-start"><span class="lab" id="p92-pv">Message</span><textarea class="nd-ta p92-pv" aria-labelledby="p92-pv" spellcheck="true"${dis}>${msg}</textarea></div><span class="p92-cnt">${msg.length} / 4 000 · what you see is exactly what's sent</span>`;
    const out = issues
      ? `<p class="nd-nosend p92-out">${ic("up")}These 2 issues leave this machine for GitHub (acme/console). The transcript and audio stay here.</p>`
      : `<p class="nd-nosend p92-out">${ic("up")}This text leaves this machine for Slack (#team-updates). The transcript and audio stay here.</p>`;
    const res = {
      sending: strip("", `<span class="spin" aria-hidden="true"></span>`, `<b>Sending to Slack…</b>`),
      sending_issues: strip("", `<span class="spin" aria-hidden="true"></span>`, `<b>Creating issue 2 of 2…</b> in acme/console`),
      done_slack: strip("ok", ic("check"), `<b>Posted to #team-updates</b> · 14:02 <span class="muted">— a Slack webhook gives no link to the message.</span>`),
      done: strip("ok", ic("check"), `<b>2 issues created in acme/console</b><ul class="p92-res"><li><a href="#">#142 Send Brent the retention numbers by Thursday ↗</a></li><li><a href="#">#143 Book the GPU box for Friday's test run ↗</a></li></ul>`),
      partial: strip("amb", ic("alert"), `<b>1 of 2 created</b> — <a href="#">#142 ↗</a>. “Book the GPU box for Friday's test run” failed: GitHub answered 403, the token can't write issues in acme/console.`, `<button type="button" class="btn sm">Try the 1 left</button>`),
      failed: strip("bad", ic("alert"), `<b>Couldn't send</b> — Slack answered 404: this webhook was removed. Nothing was posted.`, `<button type="button" class="btn sm">Try again</button>`),
    }[st] || "";
    const btnLabel = issues ? "Create 2 issues" : "Send to Slack";
    const foot = ["done", "done_slack", "partial"].includes(st)
      ? `<span class="sp"></span><button type="button" class="btn primary">Done</button>`
      : st === "failed"
        ? `<a class="btn ghost" href="#/system?tab=connections">Open Connectors</a><span class="sp"></span><button type="button" class="btn">Cancel</button><button type="button" class="btn primary" disabled>${ic("ext")}${btnLabel}</button>`
        : `<span class="sp"></span><button type="button" class="btn"${busy ? " disabled" : ""}>Cancel</button><button type="button" class="btn primary"${busy ? " disabled" : ""}>${busy ? `<span class="spin" aria-hidden="true"></span>` : ic("ext")}${btnLabel}</button>`;
    const body = st === "none"
      ? `<div class="sempty" style="padding:24px 12px 18px"><div class="ic">${ic("ext")}</div><h3>No connectors yet</h3><p>Add a Slack webhook, GitHub or Linear in System → Connections → Connectors. You'll see exactly what goes before anything is sent.</p><p class="nb-add"><a class="btn primary" href="#/system?tab=connections">Open Connectors</a></p></div>`
      : `${to}${pv}${out}<div aria-live="polite">${res}</div>`;
    document.body.insertAdjacentHTML("beforeend", `<div class="li-back" aria-hidden="true"></div><div class="li-dlg nd-dlg" role="dialog" aria-modal="true" aria-labelledby="p92-h">
      <div class="lh"><h3 id="p92-h">Send · Q4 launch sync</h3><button type="button" class="iconbtn" aria-label="Close">${ic("x")}</button></div>
      <div class="lb">${body}</div>
      ${st === "none" ? "" : `<div class="lf">${foot}</div>`}</div>`);
  }

  /* ---------- 92-3 Template chips + Notes tile editor ---------- */
  if (S.chg === "tpl") {
    const st = S.state || "chips";
    const wrap = $(".ne-wrap");
    if (S.base84) {
      wrap.insertAdjacentHTML("afterbegin", st === "drafting"
        ? `<div class="spstrip ne-ai" role="status"><span class="spin" aria-hidden="true"></span><span><b>Drafting from what you said…</b> · you can leave this page. <span class="muted">Typing here stops the draft.</span></span></div>`
        : `<div class="spstrip ne-ai" role="status">${ic("spark")}<span><b>Your voice is in this recording</b> — draft your notes and to-dos from your lines. <span class="muted">${S.model || "deepseek-v4.1-flash"} · cloud: your lines leave this machine</span></span><span class="end"><button type="button" class="btn sm primary">${ic("spark")}Draft from what I said</button></span></div>`);
    }
    if (st === "chips") {
      const at = $(".ne-wrap > .ne");
      at.insertAdjacentHTML("beforebegin", `<div class="p92-tpl" role="group" aria-labelledby="p92-tl"><span class="micro" id="p92-tl">${S.base84 ? "Or start from a template" : "Start from a template"}</span>
        <button type="button" class="btn sm">1:1</button><button type="button" class="btn sm">Standup</button><button type="button" class="btn sm">Interview</button><button type="button" class="btn sm">Meeting</button>
        <a class="p92-ed" href="#/system?tab=storage&amp;sec=notes">Edit templates</a></div>`);
    }
    if (st === "applied") {
      wrap.insertAdjacentHTML("afterbegin", strip("", ic("notes"), `<b>1:1 template added</b> · Arabic headings, as the note is in Arabic`, `<button type="button" class="btn sm">Undo</button>`));
    }
    // strips and chips line up with the editor card (the approved #84 width)
    const ne = $(".ne-wrap > .ne");
    if (ne && innerWidth > 700) wrap.querySelectorAll(":scope > .spstrip, :scope > .p92-tpl").forEach((e) => (e.style.maxWidth = ne.offsetWidth + "px"));
  }
  if (S.chg === "tplset") {
    const dd = ($("#set-draft-l") || $("#set-notes-l")).nextElementSibling; // the live app may predate #84-3
    const T = [["1:1", "Updates · Blockers · My to-dos"], ["Standup", "Yesterday · Today · Blockers"], ["Interview", "Candidate · Strengths · Concerns · Decision"], ["Meeting", "Agenda · Decisions · My to-dos"]];
    const edit = S.state === "edit";
    const li = ([n, h], i) => edit && i === 1
      ? `<li class="editing"><label class="field narrow"><span class="sr">Template name</span><input value="Standup"></label>
          <textarea class="nd-ta" aria-label="Standup template (Markdown)">## Yesterday\n\n## Today\n\n## Blockers\n- [ ] </textarea>
          <span class="nt-sub">Markdown: ## headings, - [ ] to-dos. Editing a built-in uses your text for Arabic notes too.</span>
          <div class="row"><button type="button" class="btn sm ghost">Reset to built-in</button><span class="sp"></span><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Save</button></div></li>`
      : `<li><b>${n}</b><span class="nt-sub">${h}</span><span class="nt-chip">Built-in</span><button type="button" class="btn sm ghost">Edit</button></li>`;
    dd.insertAdjacentHTML("afterend", `<dt id="set-tpl-l">Templates</dt><dd><div style="flex:1;min-width:0;max-width:960px"><ul class="p92-tl" aria-labelledby="set-tpl-l">${T.map(li).join("")}</ul>
      <button type="button" class="btn sm addbtn"><span aria-hidden="true">+</span>New template</button>
      <span class="sub" style="display:block;margin-top:6px">Chips on an empty note. Clicking one fills the note once; nothing is added automatically, and a draft from what you said comes first.</span></div></dd>`);
  }
})();
