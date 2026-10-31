/**
 * #64 (proposed, review only; spec mockups/p58-proxy-parakeet-ha.md). Not imported by the app.
 * One renderer, used two ways:
 *   1. injected on the real System page by tools/p58pp-review.cjs (window.__S52 = { part, steps, state })
 *   2. inlined into mockups/p58-proxy-parakeet-ha.html (window.__P64_SHEET = true; P64.proxy / P64.ha / P64.idle)
 * Needs changes/56-home-assistant.js loaded first in sheet mode (window.__P56_SHEET = true) for P56.css + P56.proxy,
 * so the APPROVED baseline is the approved 56n/56n3 renderer itself, untouched.
 *
 *   A  proxy deltas forced by the built MP API (on top of approved 56n + 56n3)   steps a..h  → 64a..64h
 *   B  Parakeet v2 in a Home Assistant listener (stage MR), on the built MU56 form steps i..m  → 64i..64m
 *   C  idle unload time per model kind, per worker                                steps n..p  → 64n..64p
 *
 * Shipped classes only (.card .ch .end .pill .btn .kv .tmnote .chip .sel .seg .sw2 .chk .radio .wtest .tres .tag .ktag
 * .confirm) + the approved p56- classes; new CSS is scoped p64-. All data [sample] unless the caption says real:
 * Home Assistant 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, an unknown device 192.168.1.70.
 */
(function () {
  const P = (window.P64 = window.P64 || {});
  const has = (steps, l) => String(steps || "").includes(l);

  P.css = `
.ha .p64-acts{display:inline-flex;gap:8px;align-items:center}
.ha table.p56-lt.p64-lt{min-width:1180px}
.ha .p64-ro{font:600 12.5px var(--mono);color:var(--text);font-feature-settings:normal}
.ha .p64-sub{color:var(--muted);font-size:12px}
.ha .p64-strips{display:flex;flex-direction:column;gap:8px;margin:12px 13px 2px}
.ha .p64-key{display:inline-flex;align-items:center;min-height:28px;padding:3px 9px;border:1px solid var(--primary-soft-border);border-radius:var(--r-chip);background:var(--surface);font:600 12.5px var(--mono);color:var(--text);font-feature-settings:normal;overflow-wrap:anywhere;word-break:break-all;max-width:100%}
.ha .p64-once{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--amber);font-weight:600}
.ha .p64-once svg{width:13px;height:13px;flex:none}
.ha .confirm.p64-conf{margin:6px 0 0;flex-basis:100%;max-width:640px}
.ha .wtest.p64-t{margin:10px 13px 0;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-weight:500;color:var(--text-2)}
.ha .wtest.p64-t .tres{display:inline-flex;align-items:center;gap:5px}
.ha .wtest.p64-t .tres svg{width:13px;height:13px}
.ha .wtest.p64-t .sp{flex:1}
.ha .p64-count{display:flex;gap:6px 14px;flex-wrap:wrap;align-items:center;font-size:12.5px;color:var(--text-2)}
.ha .p64-count b{color:var(--text)}
.ha table.dt.p64-rq{min-width:720px}
.ha table.dt.p64-rq td{height:34px}
.ha .p64-req small{display:block;font:11px var(--mono);color:var(--faint);font-feature-settings:normal}
.ha .tag.p64-fx{background:var(--inset);border:1px solid var(--border-strong);color:var(--text-2);margin-left:6px;white-space:nowrap}
.ha .p64-ferr{flex-basis:100%;font-size:12px;color:var(--red);font-weight:500;display:flex;gap:5px}
.ha .p64-ferr svg{width:13px;height:13px;flex:none;margin-top:2px}
.ha .p64-warn{flex-basis:100%;display:flex;gap:6px;font-size:12px;color:var(--amber);font-weight:500}
.ha .p64-warn svg{width:13px;height:13px;flex:none;margin-top:2px}
.ha .p64-nourl{font-size:12.5px;color:var(--text-2)}
/* B · built MU56 form, redrawn with the approved p56- classes */
.ha .p64-kind{grid-column:1/-1}
.ha .p64-how{grid-column:1/-1;border:1px solid var(--primary-soft-border);background:var(--primary-soft);border-radius:var(--r-ctl);padding:10px 12px;font-size:12px;line-height:1.5;color:var(--text-2);display:flex;flex-direction:column;gap:5px;max-width:760px}
.ha .p64-how h4{margin:0;font-size:12.5px;font-weight:600;color:var(--text)}
.ha .p64-how ul{margin:0;padding:0 0 0 16px}
.ha .p64-how b{color:var(--text);font-weight:600}
.ha .p64-i{display:inline-flex;align-items:center;gap:4px;border:0;background:none;color:var(--primary);font:500 11.5px var(--sans);padding:0;cursor:pointer;min-height:24px}
.ha .p64-i svg{width:13px;height:13px}
.ha .p56-eng .p64-d2{font-size:11.5px;color:var(--amber);font-weight:500}
.ha .p64-cmd{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}
.ha .p64-cmd code{display:inline-flex;align-items:center;height:28px;padding:0 9px;border:1px solid var(--border);border-radius:var(--r-chip);background:var(--surface);font:600 12px var(--mono);color:var(--text);font-feature-settings:normal}
/* C · Unload when idle */
.p64-idle{display:flex;flex-direction:column;gap:6px;width:100%}
.p64-irow{display:grid;grid-template-columns:150px 190px minmax(0,1fr);gap:4px 12px;align-items:center;min-height:36px}
.p64-irow .lab{font-size:12.5px;font-weight:600;color:var(--text)}
.p64-irow .lab small{display:block;font:400 11px var(--mono);color:var(--faint);font-feature-settings:normal}
.p64-irow .sel{height:32px;min-width:0;width:100%}
.p64-irow .st{font-size:12px;color:var(--text-2);display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.p64-irow .st .dot{width:7px;height:7px;border-radius:50%;background:var(--faint);flex:none}
.p64-irow .st .dot.on{background:var(--green)}
.p64-irow .st .am{color:var(--amber);font-weight:500}
.p64-irow.off .lab{color:var(--muted)}
.p64-ihint{font-size:12px;color:var(--text-2);display:flex;gap:7px;align-items:flex-start;padding:8px 10px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--inset);max-width:760px}
.p64-ihint svg{width:14px;height:14px;flex:none;color:var(--muted);margin-top:1px}
.p64-ihint b{color:var(--text);font-weight:600}
.p64-mid{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--muted);margin-left:auto}
.p64-mid .sel{height:30px;width:auto;min-width:118px}
.p64-ptr{font-size:12.5px;color:var(--text-2)}
.p64-sheetcard{max-width:1100px}
@container syscard (max-width: 760px){
  .ha table.p56-lt.p64-lt{min-width:0}
  .ha tr.p56-main td.p56-meta small{white-space:normal}
  .ha table.dt.p64-rq td[data-l]:before{content:attr(data-l) " ";color:var(--muted);font-family:var(--sans)}
  .ha .p64-acts .btn{height:40px}
  .ha table.dt.p64-rq{min-width:0;display:block} .ha table.dt.p64-rq>thead{display:none} .ha table.dt.p64-rq>tbody{display:block}
  .ha table.dt.p64-rq tr{display:flex;flex-wrap:wrap;gap:2px 10px;padding:9px 11px;border-bottom:1px solid var(--row)}
  .ha table.dt.p64-rq td{display:inline;height:auto;padding:0;border:0;white-space:normal}
  .ha table.dt.p64-rq td.p64-res{flex-basis:100%}
  .ha .wtest.p64-t .btn{height:40px;flex:1 1 100%}
  .ha .p64-cmd .btn{height:40px}
  .ha .p64-strips .btn{height:40px}
  .ha .confirm.p64-conf .btn{height:40px;flex:1}
  .p64-irow{grid-template-columns:minmax(0,1fr);gap:4px;padding:6px 0;border-bottom:1px solid var(--row)}
  .p64-irow .sel{height:44px}
  .p64-mid{margin-left:0;width:100%} .p64-mid .sel{height:44px;flex:1}
}
@media (max-width: 760px){
  .p64-irow{grid-template-columns:minmax(0,1fr);gap:4px;padding:6px 0;border-bottom:1px solid var(--row)}
  .p64-irow .sel{height:44px}
  .p64-mid{margin-left:0;width:100%} .p64-mid .sel{height:44px;flex:1}
}`;

  const I = {
    info: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
    warn: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>',
    stop: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/></svg>',
    tick: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    x: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    chev: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>',
    lock: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  };
  const S = "[sample]";
  const HOST = "192.168.1.50", HA = "192.168.1.60", PX = 10320, R0 = 10310;
  const KEY = "lmp_Q7dK2xV9pLm4Rt8Nc1Wz5Hs0Jy3Ab6UeFgTi4Ro3f9a"; // lmp_ + 43 url-safe characters [sample]
  const btn = (t, cls = "", extra = "") => `<button type="button" class="btn sm ${cls}" ${extra}>${t}</button>`;
  const copyBtn = (what) => btn("Copy", "", `aria-label="Copy ${what}"`);
  const pill = (tone, icon, t) => `<span class="pill ${tone}">${icon ? I[icon] : '<span class="dot" aria-hidden="true"></span>'}${t}</span>`;
  const sw = (on, name) => `<span class="sw2"><input type="checkbox" ${on ? "checked" : ""} aria-label="${name} on"><i></i></span>`;
  const why = (tone, ic, t, b) => `<div class="p56-why ${tone}" role="${tone === "red" ? "alert" : "status"}">${I[ic]}<span>${t}</span><span class="sp"></span>${b || ""}</div>`;

  // =====================================================================================================
  // A · Conversation proxy (LM Studio): deltas forced by the built API (lm_proxy.py / lm_proxy_api.py)
  // states: on · keynew · rotate · test-ok · test-down · test-token · test-needtoken · test-model · test-off
  //         err-port_in_use · err-port_is_lmstudio · err-port_reserved · err-needs_allowlist · err-no_key · err-bind_failed
  //         refused · warn · fixed-err · loopback
  // =====================================================================================================
  const REASON = {
    port_in_use: ["red", "stop", `<b>Not listening: port ${PX} is used by another program on this machine.</b> Stop that program, then try again.`, btn("Try again")],
    bind_failed: ["red", "stop", `<b>Not listening: port ${PX} couldn't be opened on ${HOST}.</b> Check Network access above, then try again.`, btn("Try again")],
    port_is_lmstudio: ["red", "stop", `<b>Not listening: ${PX} is LM Studio's own port</b> (the port in System → Wording). Change LM Studio's address there.`, btn("Open Wording")],
    port_reserved: ["red", "stop", `<b>Not listening: port ${PX} is inside the listener ports.</b> Pick a Network access range that leaves ${PX} free.`, btn("Change…")],
    needs_allowlist: ["red", "stop", `<b>Not listening:</b> this port is open to your network and has no allowlist.`, btn(`Add ${HA}`) + btn("Allow any address…", "ghost danger")],
    no_key: ["red", "stop", `<b>Not listening: there is no API key yet.</b> Create one, then paste it into Home Assistant.`, btn("Create key")],
  };
  const TEST = {
    "test-ok": ["ok", `Test passed`, `· listening on :${PX} · LM Studio answered with <b>6 models</b> · <b>84 ms</b> ${S}`, ""],
    "test-down": ["bad", `Test failed`, `· LM Studio at host.docker.internal:1234 is not answering — is it running and serving on the network?`, btn("Open Wording")],
    "test-token": ["bad", `Test failed`, `· LM Studio refused the token — check it in LM Studio → Developer → Server Settings.`, btn("Open Wording")],
    "test-needtoken": ["bad", `Test failed`, `· LM Studio needs a token. Add it in System → Wording.`, btn("Open Wording")],
    "test-model": ["bad", `Test: model missing`, `· LM Studio is up, but <b>qwen3.8-4b</b> isn't in its list any more. “Always use” sends every turn to it.`, btn("Pick a model")],
    "test-off": ["bad", `Test failed`, `· the proxy isn't listening on :${PX} (see above). LM Studio answered with 6 models.`, ""],
  };
  // [time, from, route, model, always?, first, total, result, ok, mcp]
  const RQ = [
    ["14:02:12", HA, "Conversations", "qwen3.8-4b", false, "310 ms", "1.1 s", "Answered · streamed", true, 0],
    ["14:01:42", HA, "Conversations", "qwen3.8-4b", false, "420 ms", "1.9 s", "Answered · streamed", true, 1],
    ["14:01:40", HA, "Model list", "–", false, "12 ms", "14 ms", "Answered", true, 0],
    ["13:58:30", HA, "Conversations", "qwen3.8-4b", false, "–", "60.2 s", "Cut off · LM Studio went quiet for 60 s", false, 0],
    ["13:52:07", HA, "Conversations", "qwen3.8-4b", false, "–", "2 ms", "Busy · 4 answers already running", false, 0],
    ["13:40:07", HA, "Load model", "–", false, "–", "1 ms", "Refused · Load and unload is off", false, 0],
  ];

  P.proxy = function (steps, state = "on") {
    const a = (l) => has(steps, l);
    const err = state.startsWith("err-") ? state.slice(4) : null;
    const listening = !err && state !== "test-off";
    const pillH = state === "off" ? '<span class="pill neutral">Off</span>' : listening ? pill("ok", null, "Listening · :" + PX) : pill("bad", "stop", "Not listening");
    const head = `<div class="ch"><h2 id="h-px64">Conversation proxy (LM Studio)</h2><span class="note left">for Home Assistant's Local LLMs</span>
      <span class="end">${pillH}${a("d") ? btn("Test") : ""}${sw(state !== "off", "Conversation proxy")}</span></div>`;

    // strips (top of card)
    const strips = [];
    if (a("b") && err && REASON[err]) strips.push(why(...REASON[err]));
    if (a("f") && (state === "refused" || state === "warn")) {
      strips.push(why("amber", "warn", `<span class="p64-count"><span><b>3 refused</b> · missing or wrong API key</span><span><b>2 blocked</b> · address not allowed</span><span><b>1 turned away</b> · 4 answers already running</span><span class="p64-sub">since the app started · callers without the key aren't listed</span></span>`));
    }
    if (a("g") && state === "warn") {
      strips.push(why("amber", "warn", `<b>System → Wording uses OpenCode Go now.</b> The proxy still sends Home Assistant to the saved LM Studio address (host.docker.internal:1234).`, btn("Open Wording")));
      strips.push(why("amber", "warn", `<b>The LM Studio address in Wording has a user name and password in it.</b> The proxy leaves them out — use the LM Studio token instead.`, btn("Open Wording")));
    }
    if (a("g") && state === "loopback") {
      strips.push(why("amber", "lock", `<b>Only this machine can reach port ${PX}.</b> Turn on Network access above so Home Assistant can connect.`, btn("Let Home Assistant reach this machine…")));
    }
    const test = a("d") && TEST[state]
      ? `<p class="wtest p64-t" role="status"><span class="tres ${TEST[state][0]}">${TEST[state][0] === "ok" ? I.tick : I.x}${TEST[state][1]}</span><span>${TEST[state][2]}</span><span class="sp"></span>${TEST[state][3]}</p>` : "";

    // Port
    const port = a("a")
      ? `<span class="p56-port">${PX}</span><span class="sub">fixed · outside the listener ports, never LM Studio's own</span>`
      : `<span class="p56-port">${PX}</span>${btn("Edit", "ghost")}<span class="sub">same published range and allowlist rules as the listeners</span>`;

    // API key
    let key;
    if (a("c")) {
      if (state === "keynew") key = `<code class="p64-key">${KEY}</code>${copyBtn("API key")}${btn("Rotate key", "ghost")}
        <span class="p64-once">${I.info}Shown once — copy it into Home Assistant now. After this it is masked.</span>`;
      else if (state === "rotate") key = `<code class="p56-key">lmp_••••3f9a</code>${btn("Rotate key", "ghost", 'aria-expanded="true"')}<span class="sub">created 30 Oct, 14:02</span>
        <div class="confirm p64-conf" role="alertdialog" aria-labelledby="p64-rk"><p id="p64-rk"><b>Make a new key?</b> The old key stops working at once — Home Assistant gets “invalid API key” until you paste the new one.</p>
        <div class="cbtns">${btn("Cancel", "", "autofocus")}<button type="button" class="btn sm dangerfill">Make a new key</button></div></div>`;
      else if (err === "no_key") key = `<span class="sub">No key yet</span>${btn("Create key")}`;
      else key = `<code class="p56-key">lmp_••••3f9a</code>${btn("Rotate key", "ghost")}<span class="sub">created 30 Oct, 14:02</span>`;
    } else {
      key = err ? `<code class="p56-key">wsk_••••••••••••3f9a</code>${btn("Rotate key", "ghost")}<span class="sub">created 29 Oct</span>`
        : `<code class="p56-key full">wsk_7Hq2xV9pLm4Rt8Nc3f9a</code>${copyBtn("API key")}${btn("Rotate key", "ghost")}<span class="p56-once">${I.info}Shown once — copy it now. After this it is masked.</span>`;
    }

    // LM Studio
    const tokText = a("g") && state === "warn" ? "(set · saved for another address — not sent)" : state === "test-token" ? "(set · refused)" : "(set)";
    const lm = `<span>Uses your LM Studio settings from System → Wording</span><code class="p56-ro">${a("h") ? "host.docker.internal:1234" : "http://host.docker.internal:1234"}</code><button type="button" class="link">Open Wording</button>
          <span class="p56-tokl"><span>Token: from System → Wording <b>${tokText}</b></span><span class="sub">Home Assistant's key is never sent to LM Studio.</span></span>`;

    // Model
    const fixed = state === "fixed-err" || state === "test-model";
    const model = `<label class="radio"><input type="radio" name="p64pm-${steps}-${state}" ${fixed ? "" : "checked"}><span>Use the model Home Assistant asks for</span></label>
          <label class="radio"><input type="radio" name="p64pm-${steps}-${state}" ${fixed ? "checked" : ""}><span>Always use:</span></label>
          <select class="sel" aria-label="LM Studio model" ${fixed ? "" : "disabled"} ${state === "fixed-err" && a("h") ? 'aria-invalid="true" style="border-color:var(--red)"' : ""}>${state === "fixed-err" && a("h") ? "<option>Pick a model…</option>" : ""}<option>qwen3.8-4b</option><option>nvidia-nemotron-3.5-bolt-e4b</option></select>
          ${a("h") ? (state === "fixed-err" ? `<span class="p64-ferr" role="alert">${I.warn}Pick the model to always use.</span>` : `<span class="sub" style="flex-basis:100%">The list is LM Studio's own (refreshed by Test). Home Assistant still sees LM Studio's full list.</span>`) : ""}`;

    // footer: HA block + turns / requests
    const url = a("h") && state === "loopback"
      ? `<span class="p64-nourl">Turn on Network access first — until then only this machine can use the proxy.</span>`
      : `<span class="p56-cp"><span class="lab">URL</span><code>http://${HOST}:${PX}/v1</code>${copyBtn("URL")}</span>`;
    const keyCp = a("c")
      ? (state === "keynew" ? `<span class="p56-cp"><span class="lab">API key</span><code>lmp_Q7dK…3f9a</code>${copyBtn("API key")}</span>` : `<span class="p56-cp"><span class="lab">API key</span><code>the key you saved (ends 3f9a)</code></span>`)
      : `<span class="p56-cp"><span class="lab">API key</span><code>${err ? "the key you saved" : "wsk_7Hq2…3f9a"}</code>${err ? "" : copyBtn("API key")}</span>`;
    const haBlock = `<div><div class="subh">In Home Assistant → Local LLMs → LM Studio service</div>
          <span class="p56-be">In Home Assistant choose: <b>OpenAI Compatible 'Conversations' API</b></span>${url}${keyCp}</div>`;
    let right;
    if (a("e")) {
      right = `<div><div class="subh">Recent requests ${S}</div>
          <div class="tw"><table class="dt p64-rq"><thead><tr><th>Time</th><th>From</th><th>Request</th><th>Model</th><th class="num">First word</th><th class="num">Total</th><th>Result</th></tr></thead><tbody>
          ${RQ.map((r) => `<tr><td class="mono">${r[0]}</td><td class="mono">${r[1]}</td><td>${r[2]}</td><td class="mono">${r[3]}${r[4] ? '<span class="tag p64-fx">always use</span>' : ""}</td><td class="num mono" data-l="first word">${r[5]}</td><td class="num mono" data-l="total">${r[6]}</td>
            <td class="p64-res"><span class="tres ${r[8] ? "ok" : "bad"}">${r[7]}</span>${r[9] ? `<span class="tag p56-mcp" title="An MCP tool pointing at an outside server was removed from this request">MCP tool removed</span>` : ""}</td></tr>`).join("")}
          </tbody></table></div>
          <div class="hint" style="padding:6px 0 0">Last 20, memory only. What was said is never kept or logged.</div></div>`;
    } else {
      const turns = [["14:02:12", "turn on the kitchen light", "qwen3.8-4b", "1.1 s", "kept loaded"], ["14:01:42", "set a timer for ten minutes", "qwen3.8-4b", "1.9 s", "freed Turbo · 2.2 GB"], ["13:40:07", "what's the weather tomorrow", "nvidia-nemotron-3.5-bolt-e4b", "2.6 s", "kept loaded", 1]];
      right = `<div><div class="subh">Last turns ${S}</div>
          <div class="tw"><table class="dt p56-rq p56-turns"><thead><tr><th>Time</th><th>Heard</th><th>Model</th><th class="num">Answer</th><th>GPU</th></tr></thead><tbody>
          ${turns.map((t) => `<tr><td class="mono">${t[0]}</td><td class="p56-txt">“${t[1]}” →${t[5] ? '<span class="tag p56-mcp">MCP tool removed</span>' : ""}</td><td class="mono">${t[2]}</td><td class="num mono">${t[3]}</td><td>${t[4]}</td></tr>`).join("")}
          </tbody></table></div>
          <div class="hint" style="padding:6px 0 0">Memory only, last 20. Text is never logged.</div></div>`;
    }
    const strip0 = !a("b") && err ? `<div class="p56-errs">${why("red", "stop", "<b>That's LM Studio's own port</b> — pick another one (e.g. 10320).")}</div>` : "";

    return `<section class="card ha" id="p64-proxy" aria-labelledby="h-px64" style="grid-column:1/-1">${head}
      ${test}${strips.length ? `<div class="p64-strips">${strips.join("")}</div>` : strip0}
      <dl class="kv p56-pkv">
        <dt>Port</dt><dd>${port}</dd>
        <dt>Allowed</dt><dd>${err === "needs_allowlist" ? '<span class="sub" style="color:var(--muted)">none</span>' : `<span class="chip">${HA}</span><span class="sub">Home Assistant only</span>`}</dd>
        <dt>API key</dt><dd>${key}</dd>
        <dt>LM Studio</dt><dd>${lm}</dd>
        <dt>Model</dt><dd class="p56-model">${model}</dd>
        <dt>GPU</dt><dd><span>Takes turns with the listeners (Smart): loads the model as soon as a transcript is ready, never unloads mid-answer.</span></dd>
        <dt>Passed through</dt><dd class="block"><span>OpenAI 'Conversations' (<code>/v1/chat/completions</code>) · OpenAI 'Responses' (<code>/v1/responses</code>) · Anthropic 'Messages' (<code>/v1/messages</code>)</span>
          <span class="p56-also">Plus the model list (<code>/v1/models</code>), <code>/v1/completions</code> and LM Studio's read-only model info.</span>
          <div class="sub" style="margin-top:3px">Download, delete and settings are never passed through, and neither is LM Studio's own chat (<code>/api/v1/chat</code>).</div></dd>
        <dt><label for="p64-hal">Load and unload</label></dt><dd><span class="sw2"><input id="p64-hal" type="checkbox"><i></i></span><span><b>Let Home Assistant load and unload models</b></span>
          <span class="sub">When on, the GPU sharing is told, and nothing is unloaded mid-answer.</span></dd>
        <dt><label for="p64-mcp">MCP servers</label></dt><dd><span class="sw2"><input id="p64-mcp" type="checkbox"><i></i></span><span><b>Let Home Assistant use MCP servers</b></span>
          <span class="sub">Off: tools that point at outside servers are removed from requests. Home Assistant's own tools still work.</span></dd>
      </dl>
      <div class="p56-pfoot">${haBlock}${right}</div>
    </section>`;
  };

  // =====================================================================================================
  // B · Parakeet v2 in a Home Assistant listener (MR) on the BUILT MU56 card (WyomingForm.tsx / HomeAssistant.tsx)
  // view: "form" | "row" | "details" | "empty";  state: ok · how · addon · notworker · notdl · nofb · ar
  // =====================================================================================================
  const en1 = '<span class="tag p56-en">English only</span>';
  function haRow(steps, state, o = {}) {
    const b = (l) => has(steps, l);
    const pk = b("i");
    const name = "Assist EN";
    const eng = pk ? "Parakeet v2" : "Whisper Turbo";
    let sub = pk ? (b("l") ? "gpu-laptop · → Turbo if not English or over 6 s" : "gpu-laptop") : "gpu-laptop";
    let st = pill("ok", null, "Listening");
    let strip = "";
    if (b("m") && ["addon", "notworker", "notdl"].includes(state)) {
      const where = state === "addon" ? "This Mac" : "gpu-laptop";
      const t = {
        addon: `<b>Parakeet v2 needs the Parakeet add-on on This Mac.</b> Whisper Turbo answers meanwhile.`,
        notworker: `<b>Parakeet v2 isn't available on gpu-laptop — update the worker.</b> Whisper Turbo answers meanwhile.`,
        notdl: `<b>Parakeet v2 isn't downloaded on gpu-laptop.</b> Whisper Turbo answers meanwhile.`,
      }[state];
      const way = state === "addon" ? `<span class="p64-cmd"><code>make setup-parakeet</code>${copyBtn("command")}</span>` : btn("Open Workers &amp; models");
      st = pill("warn", "warn", "Listening · on fallback");
      strip = why("amber", "warn", t, way);
      if (state === "addon") sub = "This Mac · → Turbo if not English or over 6 s";
      void where;
    }
    if (b("m") && state === "nofb") {
      st = pill("bad", "stop", "Engine missing");
      sub = "gpu-laptop · no fallback";
      strip = why("red", "stop", `<b>Parakeet v2 isn't downloaded on gpu-laptop.</b> Home Assistant gets an error until you download it or pick a fallback.`, btn("Open Workers &amp; models") + btn("Edit", "ghost"));
    }
    const test = o.test ? `<p class="wtest p56-t" role="status"><span class="tres ok">${I.tick}Test passed</span> · answered by <b>${pk && b("l") ? "Parakeet v2" : "Whisper Turbo"}</b> as English · heard <q>turn on the kitchen light</q> · <b>${pk && b("l") ? "210 ms" : "412 ms"}</b> ${S}</p>` : "";
    const sub2 = [strip, test, o.det ? details(steps, state) : ""].filter(Boolean).join("");
    return `<tr class="p56-main ${sub2 ? "p56-hasSub" : ""}">
      <td class="p56-nm"><b>${name}</b><small>Home Assistant shows “${name}”</small></td>
      <td class="p56-meta" data-l="Port"><span class="p56-port">${R0}</span></td>
      <td class="p56-meta" data-l="Language">English <span class="ktag" style="margin-left:4px">en</span></td>
      <td class="p56-meta" data-l="Engine">${eng}<small>${sub}</small></td>
      <td class="p56-meta" data-l="Allowed"><span class="chip">${HA}</span></td>
      <td class="p56-st">${st}</td>
      <td class="p56-meta" data-l="Last request">2 min ago<small>${pk ? "210 ms" : "380 ms"}</small></td>
      <td class="p56-on">${sw(true, name)}</td>
      <td class="p56-a"><div class="p56-acts">${btn("Test")}${btn("Edit", "ghost")}${btn(`Details${I.chev}`, "ghost", `aria-expanded="${o.det ? "true" : "false"}"`)}</div></td>
    </tr>${sub2 ? `<tr class="p56-sub"><td colspan="9"><div style="display:flex;flex-direction:column;gap:8px">${sub2}</div></td></tr>` : ""}`;
  }
  const arRow = () => `<tr class="p56-main"><td class="p56-nm"><b>Assist AR</b><small>Home Assistant shows “Assist AR”</small></td>
      <td class="p56-meta" data-l="Port"><span class="p56-port">${R0 + 2}</span></td><td class="p56-meta" data-l="Language">Arabic <span class="ktag" style="margin-left:4px">ar</span></td>
      <td class="p56-meta" data-l="Engine">Whisper Large-v3<small>gpu-laptop</small></td><td class="p56-meta" data-l="Allowed"><span class="chip">${HA}</span></td>
      <td class="p56-st">${pill("ok", null, "Listening")}</td><td class="p56-meta" data-l="Last request">14 min ago<small>640 ms</small></td>
      <td class="p56-on">${sw(true, "Assist AR")}</td><td class="p56-a"><div class="p56-acts">${btn("Test")}${btn("Edit", "ghost")}${btn(`Details${I.chev}`, "ghost", 'aria-expanded="false"')}</div></td></tr>`;
  const table = (rows) => `<div class="tw"><table class="dt p56-lt p64-lt"><thead><tr>
      <th>Listener</th><th>Port</th><th>Language</th><th>Engine</th><th>Allowed</th><th>Status</th><th>Last request</th><th><span class="sr">On</span></th><th><span class="sr">Actions</span></th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;

  function details(steps, state) {
    const b = (l) => has(steps, l);
    const pk = b("i");
    // [time, from, len, engine, latency, result, tag, heard]
    const rows = pk && b("l") ? [
      ["14:02:11", HA, "2.1 s", "Parakeet v2", "210 ms", "Answered", "", "turn on the kitchen light"],
      ["14:01:40", HA, "3.4 s", "Turbo", "690 ms", "Answered", "fallback · not English", "شغّل المروحة"],
      ["13:58:02", HA, "4.2 s", "Turbo", "6.9 s", "Answered", "fallback · Parakeet over 6 s", "set a timer for ten minutes"],
      ["13:51:19", HA, "1.6 s", "Turbo", "520 ms", "Answered", "fallback · Parakeet missing", "lights off"],
    ] : [
      ["14:02:11", HA, "2.1 s", "Turbo", "380 ms", "Answered", "", "turn on the kitchen light"],
      ["14:01:40", HA, "3.4 s", "Turbo", "640 ms", "Answered", "", "set a timer for ten minutes"],
      ["13:51:19", HA, "1.6 s", "Turbo", "–", "Busy · Home Assistant got an error", "", ""],
    ];
    const info = pk && b("l") ? `<li><span>Home Assistant lists <b>Parakeet v2 (English)</b> for this entry; the Turbo fallback isn't listed.</span></li>` : "";
    return `<div class="p56-det"><div><div class="subh">Add it in Home Assistant</div>
      <ol class="p56-steps"><li><span>Settings → <b>Devices &amp; services</b> → <b>Add integration</b> → <b>Wyoming Protocol</b></span></li>
      <li><span>Host <code class="mono">${HOST}</code> · Port <code class="mono">${R0}</code>, then <b>Submit</b></span></li>
      <li><span>Settings → <b>Voice assistants</b> → <b>English</b> → Speech-to-text: <b>Assist EN</b></span></li>${info}</ol></div>
      <div><div class="subh">Last requests</div><div class="tw"><table class="dt p56-rq"><thead><tr><th>Time</th><th>From</th><th class="num">Length</th><th>Engine</th><th class="num">Latency</th><th>Result</th><th>Heard ${S}</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td class="mono">${r[0]}</td><td class="mono">${r[1]}</td><td class="num mono">${r[2]}</td><td>${r[3]}</td><td class="num mono">${r[4]}</td><td><span class="tres ${r[5] === "Answered" ? "ok" : "bad"}">${r[5]}</span>${r[6] ? `<span class="p56-fb">${r[6]}</span>` : ""}</td><td class="p56-txt">${r[7] ? "“" + r[7] + "”" : '<span style="color:var(--faint)">–</span>'}</td></tr>`).join("")}
      </tbody></table></div><div class="hint">Last 20, kept in memory only and cleared when the app restarts. Not saved to History.</div></div></div>`;
  }

  function form(steps, state) {
    const b = (l) => has(steps, l);
    const ar = state === "ar";
    const pk = b("i") && !ar;
    const sel = pk ? "parakeet" : ar ? "large" : "turbo";
    const pkLine = (() => {
      if (ar) return "English only: pick Whisper for Arabic";
      if (!b("i")) return "fastest for English · arrives in a later update";
      if (b("m") && state === "addon") return '<span class="p64-d2">needs the add-on on This Mac · make setup-parakeet</span>';
      if (b("m") && state === "notworker") return '<span class="p64-d2">not on gpu-laptop · update the worker</span>';
      if (b("m") && (state === "notdl" || state === "nofb")) return '<span class="p64-d2">not downloaded on gpu-laptop · Workers &amp; models</span>';
      return "fastest for English · no word list";
    })();
    const E = (id, name, d, tags, dis) => `<label class="${id === sel ? "on" : ""} ${dis ? "off" : ""}"><input type="radio" name="p64eng-${steps}-${state}" ${id === sel ? "checked" : ""} ${dis ? "disabled" : ""}>
        <b>${name}${tags}</b><span class="p56-d">${d}</span></label>`;
    const pkOff = ar || !b("i");
    const fb = pk && b("j") ? `
      <label class="fl"><span>If Parakeet v2 can't answer</span><select class="sel"><option>Use Whisper Turbo (recommended)</option><option>Use Whisper Large-v3</option><option>No fallback: Home Assistant gets an error</option></select>
        <span class="fh">Speech that isn't clearly English, or no answer in 6 s, goes here. <button type="button" class="p64-i" aria-expanded="${state === "how"}">${I.info}How this works</button></span></label>` : "";
    const how = pk && b("j") && state === "how" ? `<div class="p64-how" role="region" aria-label="How Parakeet and the fallback work">
        <h4>How Parakeet v2 and the fallback work</h4>
        <ul><li>Each command is checked first. <b>English, at least 80 % sure</b> → Parakeet v2 answers.</li>
        <li>Anything else (Arabic, mixed, unsure) → the fallback answers, so nothing is lost.</li>
        <li>If Parakeet v2 hasn't answered after <b>6 s</b>, or it is missing, the fallback answers.</li>
        <li>Home Assistant lists this entry as <b>Parakeet v2 (English)</b>. Last requests show which engine answered and why.</li></ul></div>` : "";
    const runHint = pk ? (b("j") ? "Parakeet v2 and its fallback run here." : "Turbo answers fastest.") : ar ? "Large-v3 swaps in on the worker's GPU the first time (a few seconds)." : "Turbo answers fastest.";
    const dictSub = pk && b("k") ? "Parakeet v2 can't take a word list — only the Whisper fallback uses it." : "Your names and words are sent as hints to Whisper.";
    return `<form class="wform p56-form" aria-label="${"New listener"}" novalidate>
      <div class="p56-h"><h3>New listener</h3><span class="note left" style="font-size:12px;color:var(--muted)">one listener per Assist pipeline</span></div>
      <div class="fl p64-kind"><span>Kind</span><div class="seg" role="group" aria-label="Kind"><button type="button" aria-pressed="true">Speech-to-text</button><button type="button" aria-pressed="false">Text-to-speech</button></div>
        <span class="fh">Assist sends what it hears to this listener.</span></div>
      <label class="fl"><span>Name <small>· Home Assistant shows this</small></span><span class="field"><input value="${ar ? "Assist AR" : "Assist EN"}"></span></label>
      <label class="fl"><span>Port <small>· 10310–10319</small></span><span class="field"><input class="mono" value="${ar ? R0 + 2 : R0}"></span><span class="fh">Free. Not 9000, 9001, 10200 or 10201.</span></label>
      <div class="fl"><span>Language</span><div class="seg" role="group" aria-label="Language"><button type="button" aria-pressed="${!ar}">English</button><button type="button" aria-pressed="${ar}">Arabic</button></div>
        <span class="fh">Home Assistant lists this listener only for ${ar ? "Arabic" : "English"} pipelines.</span></div>
      <div class="fl p56-wide"><span>Engine</span><div class="p56-eng" role="radiogroup" aria-label="Engine">
        ${E("parakeet", "Parakeet v2", pkLine, en1, pkOff)}
        ${E("turbo", "Whisper Turbo", "fast · GPU · any language", "", false)}
        ${E("large", "Whisper Large-v3", "most accurate · best for Arabic · GPU", "", false)}
        ${E("lfm3", "LFM3-Audio", ar ? "English only: pick Whisper for Arabic" : "arrives in a later update", en1 + '<span class="tag p56-opt">optional</span>', true)}
      </div></div>
      ${fb}
      <label class="fl"><span>Runs on</span><select class="sel"><option>Default worker · gpu-laptop</option><option>This Mac</option></select><span class="fh">${runHint}</span></label>
      ${how}
      <div class="fl p56-wide"><span>Allowed addresses <small>· the devices that may connect (Home Assistant's address)</small></span>
        <div class="p56-allow"><span class="chip">${HA}<button type="button" aria-label="Remove ${HA}">${I.x}</button></span>
        <span class="field"><input class="mono" placeholder="IP or range, e.g. 192.168.1.0/24" aria-label="Add an address"></span>${btn("Add")}</div>
        <span class="fh">This machine is always allowed, so Test works.</span></div>
      <div class="fl p56-wide"><div class="p56-checks">
        <label class="chk any"><input type="checkbox"><span>Allow any address on my network<small>Only on a network you trust. Needed only if Home Assistant's address changes.</small></span></label>
        <label class="chk"><input type="checkbox" checked><span>Use Dictionary terms<small>${dictSub}</small></span></label>
        <label class="chk"><input type="checkbox"><span>Keep in History<small>Off: commands are not saved. On: each one appears in History with Source “Home Assistant”.</small></span></label>
      </div></div>
      <div class="p56-fbar"><span class="sp">Starts listening as soon as you save.</span>${btn("Cancel", "ghost")}${btn("Add listener", "primary")}</div>
    </form>`;
  }

  P.ha = function (steps, view, state = "ok") {
    const b = (l) => has(steps, l);
    let body;
    if (view === "empty") {
      body = `<div class="sempty"><h3>No listeners yet</h3><p>A listener is a port Home Assistant sends voice commands to. Add one per Assist pipeline.</p>
        <div class="p56-pre"><button type="button" class="btn">English · ${b("i") ? "Parakeet v2" : "Whisper Turbo"} <small>:${R0}</small></button><button type="button" class="btn">Arabic · Whisper Large-v3 <small>:${R0 + 2}</small></button>
        <button type="button" class="btn">Speak · English · Paradee (Heart) <small>:10314</small></button></div>
        <p class="hint2" style="margin-top:10px">Presets fill in the form for your pipelines.${b("i") ? " English falls back to Whisper Turbo." : ""} Speak gives Assist a voice.</p></div>`;
    } else if (view === "form") {
      body = table(arRow()) + form(steps, state);
    } else {
      body = table(haRow(steps, state, { det: view === "details", test: view === "test" }) + arRow());
    }
    const add = view === "form" ? btn("Add listener", "primary", "disabled aria-disabled=true") : btn("Add listener", "primary");
    return `<section class="card ha" id="p64-ha" aria-labelledby="h-ha64" style="grid-column:1/-1">
      <div class="ch"><h2 id="h-ha64">Home Assistant (Wyoming)</h2><span class="note left">speech-to-text and voices for Assist</span><span class="end">${pill("ok", null, "2 listening")}${add}</span></div>
      <div style="margin-top:12px">${body}</div>
      <div class="hint top">Each listener is one Wyoming service. Text is never written to the logs.</div></section>`;
  };

  // =====================================================================================================
  // C · Unload when idle, per model kind, per worker
  // P.idle(steps, worker): worker "mac" (real This Mac: Whisper + built-in text model) | "laptop" ([sample] gpu-laptop)
  // =====================================================================================================
  const OPTS = ["1 min", "2 min", "5 min", "10 min", "15 min", "30 min", "1 hour", "2 hours", "8 hours", "24 hours", "Never — keep it loaded"];
  const selIdle = (v, label) => `<select class="sel" aria-label="${label}">${OPTS.map((o) => `<option ${o === v ? "selected" : ""}>${o}${o === v && v !== "Never — keep it loaded" ? "" : ""}</option>`).join("")}</select>`;
  P.idleBlock = function (steps, worker = "mac", o = {}) {
    const b = (l) => has(steps, l);
    const mac = worker === "mac";
    const rows = mac ? [
      ["Whisper", "large-v3-turbo", "5 min", `<span class="dot"></span>not loaded · loads on the next job`],
      ["Text model", "built-in", "5 min", `<span class="dot"></span>not loaded · loads on the next clean-up`],
      ["Voice model", "", "", `<span class="dot"></span>none on This Mac · Paradee runs in the app on the CPU and needs no unloading`, true],
    ] : [
      ["Whisper", "large-v3-turbo · default 5 min", "5 min", `<span class="dot on"></span>loaded now · unloads in about 4 min`],
      ["Text model", "qwen3.8-1.7b · default 5 min", "5 min", `<span class="dot"></span>not loaded · loads on the next clean-up`],
      ["Voice model", "LFM3-Audio · default 30 min", o.never ? "Never — keep it loaded" : "30 min", o.never ? `<span class="dot on"></span>loaded now · stays loaded · <span class="am">holds about 3.3 GB of GPU memory</span>` : `<span class="dot on"></span>loaded now · unloads in about 22 min`],
    ];
    const hint = b("o") ? `<div class="p64-ihint">${I.info}<span><b>Room for other work:</b> when Whisper or the text model needs space on the ${mac ? "Mac's memory" : "graphics card"}, ${mac ? "an idle voice model is freed first" : "an idle LFM3-Audio voice is unloaded first, even before its 30 min are up"} — never in the middle of a sentence. Speaking can free an idle text model, never Whisper.</span></div>` : "";
    return `<div class="p64-idle" role="group" aria-label="Unload when idle">
      ${rows.map((r) => `<div class="p64-irow ${r[4] ? "off" : ""}"><span class="lab">${r[0]}${r[1] ? `<small>${r[1]}</small>` : ""}</span>
        ${r[4] ? '<span class="sub" style="color:var(--muted)">—</span>' : selIdle(r[2], `Unload ${r[0]} after`)}<span class="st">${r[3]}</span></div>`).join("")}
      ${hint}
      <span class="sub" style="color:var(--muted);font-size:11.5px">Saved on the worker. Shorter frees memory sooner; the next request then waits a few seconds while the model loads. LM Studio's own models follow LM Studio's settings.</span>
    </div>`;
  };
  /** Option B: one small select on each Whisper model row (per model, not per kind). */
  P.idleRowSel = (v) => `<span class="p64-mid">Unload after ${selIdle(v, "Unload after")}</span>`;

  P.injectCss = function () {
    let st = document.getElementById("p64-css");
    if (!st) { st = document.createElement("style"); st.id = "p64-css"; document.head.appendChild(st); }
    st.textContent = P.css;
  };

  // ---------- live injection ----------
  function connectionsPanel() {
    const strip = document.querySelector(".sttabs");
    if (strip && !document.getElementById("sttab-connections")) {
      const t = document.createElement("button");
      t.type = "button"; t.setAttribute("role", "tab"); t.id = "sttab-connections"; t.textContent = "Connections";
      strip.appendChild(t);
    }
    strip && strip.querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", String(t.id === "sttab-connections")));
    document.querySelectorAll(".stpanel").forEach((p) => { if (p.id !== "stpanel-connections") p.hidden = true; });
    let panel = document.getElementById("stpanel-connections");
    if (!panel) {
      panel = document.createElement("div");
      panel.className = "stpanel sysgrid"; panel.id = "stpanel-connections"; panel.setAttribute("role", "tabpanel");
      document.querySelector("#p-system").appendChild(panel);
    }
    panel.hidden = false;
    return panel;
  }
  P.apply = function (o) {
    o = o || {};
    if (window.P56) window.P56.injectCss();
    P.injectCss();
    if (o.part === "A") {
      const html = o.approved ? window.P56.proxy(o.approved) : P.proxy(o.steps, o.state);
      connectionsPanel().innerHTML = html;
    } else if (o.part === "B") {
      connectionsPanel().innerHTML = P.ha(o.steps, o.view, o.state);
    } else if (o.part === "C") {
      if (o.where === "settings") {
        const lab = document.querySelector('label[for="set-idle"]');
        if (lab && o.steps && has(o.steps, "p")) {
          const dt = lab.closest("dt"), dd = dt.nextElementSibling;
          lab.removeAttribute("for"); lab.textContent = "Unload when idle";
          dd.innerHTML = `<span class="p64-ptr">Set per model on each worker</span><button type="button" class="link">Open Machines &amp; models</button><span class="sub">· This Mac: Whisper 5 min, text model 5 min</span>`;
        }
      } else {
        const dt = [...document.querySelectorAll("section.card dt")].find((d) => ["Idle unload", "Unload when idle"].includes(d.textContent.trim()));
        const card = dt && dt.closest("section.card");
        if (dt && o.steps && has(o.steps, "n")) {
          if (o.variant === "B") {
            dt.nextElementSibling.innerHTML = `${dt.nextElementSibling.innerHTML}<span class="sub">· set per model below</span>`;
            card.querySelectorAll(".mrow").forEach((r, i) => { const x = document.createElement("div"); x.style.cssText = "grid-column:1/-1;display:flex;padding:0 0 4px"; x.innerHTML = P.idleRowSel(i === 0 ? "5 min" : "10 min"); r.appendChild(x); });
          } else {
            dt.textContent = "Unload when idle";
            dt.nextElementSibling.className = "block";
            dt.nextElementSibling.innerHTML = P.idleBlock(o.steps, "mac");
          }
        }
        if (card) card.id = card.id || "p64-thismachine";
      }
    }
    window.__S52_APPLIED = true;
  };

  if (!window.__P64_SHEET) P.apply(window.__S52 || {});
})();
