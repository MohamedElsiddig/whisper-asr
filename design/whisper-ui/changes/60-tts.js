/**
 * #60 Text-to-speech (Paradee) — PROPOSED, review only. Not imported by the app.
 * Patches the approved #56 card (changes/56-home-assistant.js, loaded first) and the approved #57 model rows
 * (changes/57-english-engines.js, loaded first). Used two ways:
 *   1. injected on the real System page by tools/p60-review.cjs   (window.__S52 = { state })
 *   2. inlined into mockups/p60-tts.html                          (window.__P60_SHEET = true; P60.patch(root, state))
 *
 * Reuses shipped / approved classes only: .card .ch .pill .btn(.sm/.primary/.ghost/.danger) .tw table.dt .p56-* .wform .fl
 * .field .sel .seg .sw2 .chk .chip .wtest .tres .ktag .tag .mrow .mid .mnm .msz .mspd .mst .wsdot .mnote .merr .mdl .pbar.
 * New CSS is prefixed p60-.
 *
 * Paradee facts (HF sahilmahendrakar/Paradee-8M-v1.2, read 29 Oct): onnx/paradee_int8.onnx 8.45 MB (owner wyoming-paradee README), Apache-2.0, 24 kHz,
 * English only, voices af_heart · am_puck (American) · bf_isabella · bm_fable (British), ≤ 512 tokens per call.
 * Everything else is [sample]: HA 192.168.1.60, laptop 192.168.1.50, ports 10310–10319, revision hash, requests, timings.
 *
 * States
 *  Connections (#56 card in the root):  empty · list · form · howto · voices · voices-playing · voices-b · test · requests · errors
 *  Workers & models (.models in root):  models · models-dl · models-prog · models-err
 */
(function () {
  const P = (window.P60 = window.P60 || {});
  const HA = "192.168.1.60", HOST = "192.168.1.50", PORT = 10314;
  const S = "[sample]";

  P.css = `
.ha .ktag.p60-kind{margin-left:8px;color:var(--text-2);border-color:var(--border-strong)}
.ha .ktag.p60-kind svg{width:11px;height:11px;margin-right:4px;flex:none}
.ha tr.p60-tts td.p56-nm b{display:inline}
.ha .sempty .p56-pre .btn.p60-speak{border-style:solid}
.ha .p60-eng{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap;min-height:38px;padding:7px 11px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--inset);font-size:12.5px;color:var(--text-2)}
.ha .p60-eng b{color:var(--text);font-weight:600}
.ha .p60-eng .wsdot{font-size:12px}
.ha .p60-eng .p60-open{margin-left:auto}
.ha .p60-voices{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.ha .p60-v{position:relative;display:flex;flex-direction:column;border:1px solid var(--btn-border);border-radius:var(--r-ctl);background:var(--surface)}
.ha .p60-v label{display:flex;flex-direction:column;gap:2px;padding:10px 12px 6px 34px;cursor:pointer;position:relative}
.ha .p60-v input{position:absolute;left:12px;top:12px;width:15px;height:15px;margin:0;accent-color:var(--primary)}
.ha .p60-v b{font-size:13px;font-weight:600;color:var(--text)}
.ha .p60-v .p60-acc{font-size:11.5px;color:var(--muted)}
.ha .p60-v .p60-mos{font-size:11px;color:var(--faint)}
.ha .p60-v code{font:11px var(--mono);color:var(--faint);font-feature-settings:normal}
.ha .p60-v .tag.p60-def{margin-left:4px}
.ha .p60-v.on{border-color:var(--primary);box-shadow:0 0 0 1px var(--primary) inset;background:var(--primary-soft)}
.ha .p60-v .p60-pl{display:flex;align-items:center;gap:8px;padding:0 10px 10px 34px}
.ha .p60-v .p60-pl .pbar{flex:1;margin:0;min-width:40px;background:var(--inset)}
.ha .p60-v .p60-pl .p60-t{font:11.5px var(--mono);color:var(--muted);font-feature-settings:"tnum" 1}
.ha .btn.p60-play svg{width:11px;height:11px;flex:none}
.ha .btn.p60-play{gap:5px}
.ha .p60-vsel{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ha .p60-vsel .sel{min-width:280px}
.ha .p60-sample{font-size:11.5px;color:var(--muted)}
.ha .p60-sample q{color:var(--text-2)}
.ha .wtest.p56-t .btn.p60-play{margin-left:4px}
.ha .p60-note{display:flex;gap:8px;align-items:flex-start;font-size:12px;color:var(--text-2)}
.ha .p60-note svg{width:14px;height:14px;flex:none;color:var(--muted);margin-top:1px}
.ha .p60-vt small{display:block;font-size:11px;color:var(--faint)}
/* Workers & models · voices group */
.models .p60-mh{margin-top:16px;padding-top:12px;border-top:1px solid var(--border)}
.models .p60-vl{order:5;grid-column:1/-1;font-size:12px;color:var(--muted);padding-top:1px}
.models .p60-vl b{color:var(--text-2);font-weight:600}
.models .mrow.p60-slot{background:var(--inset);border-style:dashed;border-color:var(--border-strong)}
.models .mrow.p60-slot .mnm{color:var(--text-2)}
.models .mrow.p60-slot .mspd b{color:var(--text-2);font-weight:600}
.models .mrow.p60-slot .mst{justify-content:flex-end;font-size:11.5px;color:var(--muted);text-align:right}
.models .ktag.p60-ar{margin-left:0}
.models .p60-lic{display:block;font:11px var(--mono);color:var(--faint);margin-top:2px;font-feature-settings:normal}
.models .merr.p60-err{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.models .merr.p60-err .btn{margin-left:auto}
@container syscard (max-width: 760px){
  .ha .p60-voices{grid-template-columns:repeat(2,minmax(0,1fr))}
  .ha .p60-v label{min-height:44px}
  .ha .p60-v .btn.p60-play{height:40px}
  .ha .p60-vsel .sel{min-width:0;flex:1 1 100%;height:40px}
  .ha .p60-vsel .btn{height:40px;flex:1}
  .ha .p60-eng .p60-open{margin-left:0;height:40px}
  .ha .wtest.p56-t .btn.p60-play{height:40px;margin-left:0}
  .ha .ktag.p60-kind{margin-left:6px}
  .ha .p56-det table.dt.p60-rq td[data-u]:after{content:" " attr(data-u);font-family:var(--sans);color:var(--muted)}
  .ha .p56-det table.dt.p60-rq td.p60-na{display:none}
  .ha .p56-det table.dt.p60-rq td.p60-vt small{display:inline;margin-left:4px}
}
@container syscard (max-width: 420px){ .ha .p60-voices{grid-template-columns:minmax(0,1fr)} }
@media (max-width: 760px){
  .models .mrow.p60-slot .mst{justify-content:flex-start;text-align:left}
  .models .mst .btn{height:36px}
}`;

  const I = {
    tick: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    x: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    chev: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>',
    warn: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>',
    stop: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/></svg>',
    info: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
    lock: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
    play: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="M7 4.5v15l12.5-7.5Z"/></svg>',
    sq: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>',
    spk: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4Z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/></svg>',
  };
  const btn = (t, cls = "", extra = "") => `<button type="button" class="btn sm ${cls}" ${extra}>${t}</button>`;
  const pill = (tone, t) => `<span class="pill ${tone}"><span class="dot" aria-hidden="true"></span>${t}</span>`;
  const pillI = (tone, ic, t) => `<span class="pill ${tone}">${I[ic]}${t}</span>`;
  const sw = (on, name) => `<span class="sw2"><input type="checkbox" ${on ? "checked" : ""} aria-label="${name} on"><i></i></span>`;
  const copyBtn = (what) => btn("Copy", "", `aria-label="Copy ${what}"`);
  const kind = `<span class="ktag p60-kind" title="Home Assistant uses it as the pipeline's Text-to-speech">${I.spk}Text-to-speech</span>`;

  const VOICES = [
    ["af_heart", "Heart", "American English · female", "4.40"],
    ["am_puck", "Puck", "American English · male", "4.32"],
    ["bm_fable", "Fable", "British English · male", "4.18"],
    ["bf_isabella", "Isabella", "British English · female", "4.06"],
  ];
  const SAMPLE = "Hello, I'm your Home Assistant voice. The kitchen light is on.";

  // ---------- 60a · the TTS listener row (same 10 columns as the approved 56c rows) ----------
  const TTS = { name: "Speak EN", port: PORT, voice: "Heart", last: "1 min ago", lat: "190 ms", st: "listen" };
  function row(o = {}) {
    const r = { ...TTS, ...o };
    const sub = o.sub || "";
    const status = { listen: pill("ok", "Listening"), missing: pillI("bad", "stop", "Engine missing") }[r.st];
    return `<tr class="p56-main p60-tts ${sub ? "p56-hasSub" : ""}">
      <td class="p56-nm"><b>${r.name}</b>${kind}<small>Home Assistant shows “${r.name}”</small></td>
      <td class="p56-meta" data-l="Port"><span class="p56-port">${r.port}</span></td>
      <td class="p56-meta" data-l="Language">English <span class="ktag" style="margin-left:4px">en</span></td>
      <td class="p56-meta" data-l="Engine">Paradee<small>voice: ${r.voice} · CPU</small></td>
      <td class="p56-meta" data-l="Allowed"><span class="chip">${HA}</span></td>
      <td class="p56-meta" data-l="GPU sharing">No GPU needed<small>CPU only</small></td>
      <td class="p56-st">${status}</td>
      <td class="p56-meta" data-l="Last request">${r.last ? `${r.last}<small>${r.lat}</small>` : '<span style="color:var(--muted)">none yet</span>'}</td>
      <td class="p56-on">${sw(true, r.name)}</td>
      <td class="p56-a"><div class="p56-acts">${btn("Test")}${btn("Edit", "ghost")}${btn(`Details${I.chev}`, "ghost", `aria-expanded="${o.open ? "true" : "false"}"`)}</div></td>
    </tr>${sub ? `<tr class="p56-sub"><td colspan="10">${sub}</td></tr>` : ""}`;
  }

  // ---------- 60a · Add it in Home Assistant (TTS copy block) ----------
  const howto = () => `<div>
      <div class="subh">Add it in Home Assistant</div>
      <ol class="p56-steps">
        <li><span>Settings → <b>Devices &amp; services</b> → <b>Add integration</b> → <b>Wyoming Protocol</b></span></li>
        <li><span>Enter these, then <b>Submit</b>:<br>
          <span class="p56-cp"><span class="lab">Host</span><code>${HOST}</code>${copyBtn("host")}</span>
          <span class="p56-cp"><span class="lab">Port</span><code>${PORT}</code>${copyBtn("port")}</span></span></li>
        <li><span>Settings → <b>Voice assistants</b> → <b>English</b> → Text-to-speech: <b>Speak EN</b> · Voice: <b>Heart</b></span></li>
      </ol>
      <div class="hint">Each port is its own Wyoming entry: add this one next to your speech-to-text listener. Home Assistant lists all four voices; the one picked there wins.</div>
    </div>`;

  // ---------- 60d · Last requests for TTS (length only, never the text) ----------
  const REQ = [
    ["14:02:12", HA, "38", "Heart", "", "2.4 s", "160 ms", "ok"],
    ["14:01:43", HA, "112", "Heart", "", "6.8 s", "470 ms", "ok"],
    ["13:59:20", HA, "1,240", "Heart", "", "74 s", "5.1 s", "parts"],
    ["13:55:02", HA, "64", "Fable", "asked by Home Assistant", "3.9 s", "270 ms", "ok"],
    ["13:58:02", "192.168.1.77", "–", "–", "", "–", "–", "deny"],
  ];
  const outcome = {
    ok: '<span class="tres ok">Spoken</span>',
    parts: '<span class="tres ok">Spoken</span><span class="p56-sm" style="display:inline;margin-left:6px">in 9 parts</span>',
    deny: '<span class="tres bad">Blocked · not in allowlist</span>',
  };
  const requests = (empty) => `<div>
      <div class="subh">Last requests</div>
      ${empty ? '<div class="p56-none">No requests yet. Ask your voice assistant something, or press Test.</div>' : `<div class="tw"><table class="dt p56-rq p60-rq"><thead><tr><th>Time</th><th>From</th><th class="num">Characters</th><th>Voice</th><th class="num">Audio</th><th class="num">Generation</th><th>Result</th></tr></thead><tbody>
        ${REQ.map((q) => `<tr><td class="mono">${q[0]}</td><td class="mono">${q[1]}</td><td class="num mono ${q[2] === "–" ? "p60-na" : ""}" data-u="characters">${q[2]}</td><td class="p60-vt ${q[3] === "–" ? "p60-na" : ""}">${q[3]}${q[4] ? `<small>${q[4]}</small>` : ""}</td><td class="num mono ${q[5] === "–" ? "p60-na" : ""}" data-u="audio">${q[5]}</td><td class="num mono ${q[6] === "–" ? "p60-na" : ""}" data-u="to generate">${q[6]}</td><td>${outcome[q[7]]}</td></tr>`).join("")}
      </tbody></table></div>`}
      <div class="hint">Only the length is kept, never the text. Last 20, in memory only, cleared when the app restarts.</div>
    </div>`;
  const details = (empty) => `<div class="p56-det">${howto()}${requests(empty)}</div>`;

  // ---------- 60c · voice picker ----------
  function voiceCards(playing) {
    return `<div class="fl p56-wide"><span id="p60-vlab">Default voice <small>· Home Assistant can pick another of the four</small></span>
      <div class="p60-voices" role="radiogroup" aria-labelledby="p60-vlab">
        ${VOICES.map(([id, n, acc, mos], i) => {
          const on = i === 0, pl = playing && i === 0;
          return `<div class="p60-v ${on ? "on" : ""}"><label><input type="radio" name="p60v" ${on ? "checked" : ""}><b>${n}${on ? ' <span class="tag p60-def">default</span>' : ""}</b><span class="p60-acc">${acc}</span><span class="p60-mos"><code>${id}</code> · <span title="Naturalness score from the model's author (UTMOS, out of 5)">UTMOS ${mos}</span></span></label>
            <div class="p60-pl">${pl
              ? `${btn(`${I.sq}Stop`, "p60-play", `aria-pressed="true" aria-label="Stop the ${n} sample"`)}<span class="pbar" aria-hidden="true"><i style="width:45%"></i></span><span class="p60-t">0:02 / 0:04</span>`
              : btn(`${I.play}Play`, "p60-play", `aria-label="Play a sample of ${n}"`)}</div></div>`;
        }).join("")}
      </div>
      <span class="p60-sample">Plays: <q>${SAMPLE}</q> · made on this machine, nothing is sent out.</span></div>`;
  }
  const voiceSelect = (b) => `<div class="fl p56-wide"><span id="p60-vlab">Default voice <small>· Home Assistant can pick another of the four</small></span>
      <div class="p60-vsel"><select class="sel" aria-labelledby="p60-vlab">${VOICES.map(([id, n, acc, mos], i) => `<option>${n} · ${acc}${i === 0 ? " (default)" : ""}</option>`).join("")}</select>
      ${b ? btn(`${I.play}Play sample`, "p60-play", 'aria-label="Play a sample of the chosen voice"') : ""}</div>
      ${b ? `<span class="p60-sample">Plays: <q>${SAMPLE}</q> · made on this machine, nothing is sent out.</span>` : ""}</div>`;

  // ---------- 60a · Add listener form, Text-to-speech kind ----------
  function form(o = {}) {
    const voice = o.voice === "cards" ? voiceCards(o.playing) : voiceSelect(o.voice === "select-play");
    return `<form class="wform p56-form p60-form" aria-labelledby="p60-fh" novalidate>
      <div class="p56-h"><h3 id="p60-fh">New listener</h3><span class="note left" style="font-size:12px;color:var(--muted)">one listener per Assist pipeline</span></div>
      <div class="fl p56-wide"><span id="p60-kd">Kind</span>
        <div class="seg" role="group" aria-labelledby="p60-kd"><button type="button" aria-pressed="false">Speech-to-text</button><button type="button" aria-pressed="true">Text-to-speech</button></div>
        <span class="fh">Assist speaks its answers with this voice.</span></div>
      <label class="fl"><span>Name <small>· Home Assistant shows this</small></span><span class="field"><input value="Speak EN"></span></label>
      <label class="fl"><span>Port <small>· 10310–10319</small></span><span class="field"><input class="mono" inputmode="numeric" value="${PORT}"></span><span class="fh">Free. Not 9000, 9001, 10200 or 10201.</span></label>
      <div class="fl"><span id="p60-lg">Language</span>
        <div class="seg" role="group" aria-labelledby="p60-lg"><button type="button" aria-pressed="true">English</button><button type="button" aria-pressed="false" disabled aria-disabled="true" aria-describedby="p60-arn">Arabic</button></div>
        <span class="fh" id="p60-arn">Arabic voice: not chosen yet.</span></div>
      <div class="fl p56-wide"><span>Engine</span>
        <div class="p60-eng"><b>Paradee</b><span>v1.2 · English · this machine's CPU · 8.45 MB</span><span class="wsdot ok"><span class="dot"></span>installed</span><button type="button" class="btn sm ghost p60-open">Open Workers &amp; models</button></div></div>
      ${voice}
      <div class="fl p56-wide"><span>Allowed addresses <small>· the devices that may connect (Home Assistant's address)</small></span>
        <div class="p56-allow"><span class="chip">${HA}<button type="button" aria-label="Remove ${HA}">${I.x}</button></span>
          <span class="field"><input class="mono" placeholder="IP or range, e.g. 192.168.1.0/24" aria-label="Add an address"></span>${btn("Add")}</div>
        <span class="fh">This machine is always allowed, so Test works.</span></div>
      <div class="fl p56-wide"><div class="p56-checks">
        <label class="chk any"><input type="checkbox"><span>Allow any address on my network<small>Only on a network you trust. Needed only if Home Assistant's address changes.</small></span></label>
        <div class="p60-note">${I.lock}<span>The text Home Assistant sends is never saved or logged. Last requests keep only its length.</span></div>
      </div></div>
      <div class="p56-fbar"><span class="sp">Starts listening as soon as you save.</span>${btn("Cancel", "ghost")}${btn("Add listener", "primary")}</div>
    </form>`;
  }

  const testOk = `<p class="wtest p56-t" role="status"><span class="tres ok">${I.tick}Test passed</span>
    · spoke the sample with <b>Heart</b> · 3.4 s of audio, generated in <b>210 ms</b>${btn(`${I.play}Play`, "p60-play", 'aria-label="Play the test audio"')}</p>`;

  // ---------- patch the #56 card ----------
  function patchCard(root, state) {
    const card = root.querySelector("#p56-card, [id^=p56-card]");
    if (!card) return;
    const note = card.querySelector(".ch .note");
    if (note) note.textContent = "speech-to-text and text-to-speech for Assist";
    if (state === "empty") {
      const pre = card.querySelector(".sempty .p56-pre");
      if (pre) pre.insertAdjacentHTML("beforeend", `<button type="button" class="btn p60-speak">Speak · English · Paradee (Heart) <small>:${PORT}</small></button>`);
      const h = card.querySelector(".sempty .hint2");
      if (h) h.textContent = "Presets use your two pipelines. English falls back to Whisper Turbo. Speak gives Assist a voice.";
      const p = card.querySelector(".sempty > p");
      if (p) p.textContent = "A listener is a port Home Assistant connects to: one to hear Assist, one to speak its answers.";
      return;
    }
    const tb = card.querySelector("table.p56-lt > tbody");
    const cnt = card.querySelector(".ch .end .pill");
    if (cnt && state !== "errors") cnt.innerHTML = '<span class="dot" aria-hidden="true"></span>3 listening';
    let sub = "", open = false, extra = "", o = {};
    switch (state) {
      case "howto": sub = details(true); open = true; o = { last: "" }; break;
      case "requests": sub = details(false); open = true; break;
      case "test": sub = testOk; break;
      case "errors":
        o = { st: "missing", last: "1 h ago", lat: "190 ms" };
        sub = `<div class="p56-why red">${I.stop}<span><b>Paradee isn't downloaded on this machine.</b> Home Assistant gets an error until you download it (8.45 MB).</span><span class="sp"></span>${btn("Open Workers &amp; models")}</div>`;
        if (cnt) cnt.outerHTML = pillI("bad", "stop", "1 not listening");
        break;
      case "form": extra = form({ voice: "select" }); break;
      case "voices": extra = form({ voice: "cards" }); break;
      case "voices-playing": extra = form({ voice: "cards", playing: true }); break;
      case "voices-b": extra = form({ voice: "select-play" }); break;
    }
    if (tb) tb.insertAdjacentHTML("beforeend", row({ ...o, sub, open }));
    if (extra) {
      card.querySelectorAll(".p56-form").forEach((f) => f.remove());
      const tw = card.querySelector(".tw");
      tw.parentElement.insertAdjacentHTML("beforeend", extra);
      const add = card.querySelector(".ch .end .btn.primary");
      if (add) { add.disabled = true; add.setAttribute("aria-disabled", "true"); }
    }
  }

  // ---------- 60b · Workers & models: voices group ----------
  const LIC = `Paradee-8M v1.2 · Apache-2.0 · rev 4c1e7a2 ${S}`;
  function paradeeRow(mode) {
    let st = "", extra = "";
    if (mode === "models") st = `<span class="wsdot ok"><span class="dot"></span>installed</span><span class="tag" title="Used by the Speak EN listener">used by Speak EN</span>${btn("Remove", "ghost danger", 'aria-label="Remove Paradee from disk"')}`;
    if (mode === "models-dl") st = `<span class="wsdot off"><span class="dot"></span>not downloaded</span>${btn("Download · 8.45 MB")}`;
    if (mode === "models-prog") st = `<span class="mdl"><span class="mdt">5.2 of 8.45 MB</span><span class="pbar" aria-label="Downloading Paradee, 62%"><i style="width:62%"></i></span></span>${btn("Cancel", "ghost")}`;
    if (mode === "models-err") {
      st = `<span class="wsdot bad"><span class="dot"></span>not used</span>`;
      extra = `<div class="merr p60-err" role="alert"><span><b>The download didn't match the pinned file</b>, so it was deleted and isn't used.</span>${btn("Retry download")}</div>`;
    }
    return `<li class="mrow">
      <div class="mid"><code>paradee-8m-v1.2</code><span class="mnm">Paradee</span><span class="ktag p57-en">English only</span></div>
      <span class="msz">8.45 MB</span>
      <span class="mspd">CPU · ~14× realtime (Pi 5) · no GPU memory<small class="p60-lic">${LIC}</small></span>
      <span class="mst">${st}</span>
      <div class="p60-vl">Voices: <b>Heart</b> (default), <b>Puck</b> · American English &nbsp;·&nbsp; <b>Fable</b>, <b>Isabella</b> · British English</div>${extra}
    </li>`;
  }
  const arabicSlot = `<li class="mrow p60-slot" aria-label="Arabic voice, not chosen yet">
      <div class="mid"><span class="mnm">Arabic voice</span><span class="ktag p60-ar">Arabic</span></div>
      <span class="msz">–</span>
      <span class="mspd"><b>Not chosen yet</b></span>
      <span class="mst">Decided after the laptop test: LFM3-Audio or Piper Arabic</span>
    </li>`;
  function patchModels(root, state) {
    const m = root.querySelector(".models");
    if (!m) return;
    m.querySelectorAll(".p60-g").forEach((e) => e.remove());
    m.insertAdjacentHTML("beforeend", `<div class="p60-g"><div class="mh2 p60-mh"><span class="micro" id="p60-vh">Voices · text-to-speech</span><span class="fold">Run inside the app on this machine's CPU</span></div>
      <ul class="mlist" aria-labelledby="p60-vh">${paradeeRow(state)}${arabicSlot}</ul>
      <p class="mnote">Checked against the pinned file after every download. Used by Speak listeners (System → Connections) and the API.</p></div>`);
  }

  P.injectCss = function () {
    let st = document.getElementById("p60-css");
    if (!st) { st = document.createElement("style"); st.id = "p60-css"; document.head.appendChild(st); }
    st.textContent = P.css;
  };
  P.patch = function (root, state) {
    P.injectCss();
    if (String(state).startsWith("models")) patchModels(root, state);
    else patchCard(root, state);
  };

  if (!window.__P60_SHEET) {
    const o = window.__S52 || {};
    try { if (o.state) P.patch(document, o.state); } catch (e) { console.log("p60 error", e && e.message); }
    window.__S52_APPLIED = true;
  }
})();
