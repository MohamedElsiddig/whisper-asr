/**
 * #50 — Remote worker setup (design proposal, nothing built). Owner approved every recommendation.
 *
 * Injected on the real app (System → Workers & models) next to the shipped `Add worker` button. The dialog
 * reuses the app's modal shell (change 36: `.li-back .li-dlg .lh .lb .lf`), the app's `.btn/.seg/.field/.mono`
 * and the shipped worker form for the manual path.
 *
 *   window.__D50 = { state }
 *
 *   "choose"          the new chooser: Set up automatically / I already run a worker / Set up this machine
 *   "code"            step 1 — the command, the code, the expiry, the plain-HTTP note
 *   "progress"        step 3 of 6 — LIVE: polling every 1 s, the steps advance on their own,
 *                     the current step carries a live detail, the log appends and scrolls, elapsed ticks
 *   "reconnect"       the same card with `Reconnecting…` — polling dropped, nothing is lost
 *   "done"            the worker row + Make it the default
 *   "url"             the manual path (today's form, unchanged)
 *   "machine"         set up this machine (Docker or the Mac Python path)
 *   "fail-*"          one sentence per failure + the one action that fixes it
 *   "wait-mac-fw"     a waiting state, not a failure
 *
 * Every host, IP, code and timing is SAMPLE DATA. The app shell, the card and the shipped form are real.
 */
(() => {
  const cfg = window.__D50 || {};
  const state = cfg.state || "choose";

  const CODE = "KITE-7M42";
  const APP_URL = "http://192.168.1.50:8010";
  const HOST = "whisper-gpu";
  const HOST_URL = "192.168.1.60:9001";

  const CSS = `
/* ---- #50: remote worker setup ---- */
.w50-back { position: fixed; inset: 0; background: rgba(10,14,22,.45); z-index: 40; }
.w50-dlg { position: fixed; z-index: 41; top: 50%; left: 50%; transform: translate(-50%, -50%); width: 520px;
  max-width: calc(100vw - 32px); max-height: calc(100vh - 48px); display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
  box-shadow: 0 24px 64px rgba(16,24,40,.24); overflow: hidden; }
[data-theme=dark] .w50-dlg { box-shadow: 0 24px 64px rgba(0,0,0,.6); }
.w50-dlg .lh { display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 8px 0 16px; border-bottom: 1px solid var(--border); flex: none; }
.w50-dlg .lh h3 { margin: 0; font-size: 14px; font-weight: 600; }
.w50-dlg .lh .step { margin-left: auto; font-size: 11px; font-weight: 600; color: var(--muted);
  background: var(--inset); border: 1px solid var(--border); border-radius: var(--r-pill); padding: 2px 8px; }
.w50-dlg .lb { padding: 14px 16px 6px; overflow: auto; min-height: 0; }
.w50-dlg .lb h4 { margin: 0 0 4px; font-size: 13.5px; }
.w50-dlg .lb p.sub { margin: 0 0 12px; font-size: 12px; color: var(--muted); }
.w50-dlg .lf { display: flex; align-items: center; gap: 8px; padding: 12px 16px 14px; flex: none; }
.w50-dlg .lf .sp { flex: 1; }

.w50-src { display: flex; gap: 11px; align-items: flex-start; padding: 12px; border: 1px solid var(--border);
  border-radius: var(--r-ctl); margin-bottom: 8px; background: var(--surface); cursor: pointer; }
.w50-src.on { border-color: var(--primary); background: var(--primary-soft); }
.w50-src b { display: block; font-size: 13px; }
.w50-src.on b { color: var(--primary); }
.w50-src small { display: block; margin-top: 2px; font-size: 11.5px; color: var(--muted); line-height: 1.4; }
.w50-src .eta { margin-left: auto; flex: none; font-size: 10.5px; color: var(--muted); white-space: nowrap; }
.w50-link { display: inline-flex; align-items: center; gap: 6px; border: 0; background: none; padding: 4px 0;
  font: 600 12px var(--sans); color: var(--primary); cursor: pointer; }
.w50-link:hover { text-decoration: underline; text-underline-offset: 2px; }

/* the command block */
.w50-cmd { position: relative; margin: 0 0 10px; padding: 10px 12px; border-radius: var(--r-ctl);
  background: var(--inset); border: 1px solid var(--border); font: 11.5px/1.55 var(--mono);
  font-feature-settings: normal; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--text); }
.w50-cmd .cp { position: absolute; top: 6px; right: 6px; height: 24px; padding: 0 8px; font: 600 11px var(--sans);
  border: 1px solid var(--btn-border); border-radius: var(--r-chip); background: var(--surface);
  color: var(--text-2); cursor: pointer; }
.w50-code { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 0 0 10px; font-size: 12px; color: var(--muted); }
.w50-code b { font: 700 14px var(--mono); letter-spacing: .06em; color: var(--text); }
.w50-code .exp { margin-left: auto; font-variant-numeric: tabular-nums; }
.w50-note { display: flex; gap: 8px; align-items: flex-start; margin: 0; padding: 9px 11px; border-radius: var(--r-ctl);
  background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 34%, var(--border));
  font-size: 11.5px; line-height: 1.45; color: var(--text-2); }
.w50-note.warn { background: var(--red-soft); border-color: color-mix(in srgb, var(--red) 32%, var(--border)); }
.w50-live { display: inline-flex; align-items: center; gap: 6px; margin-left: auto; height: 20px; padding: 0 8px;
  border-radius: var(--r-pill); background: var(--green-soft); color: var(--green-ink); font-size: 10.5px;
  font-weight: 700; letter-spacing: .03em; text-transform: uppercase; }
.w50-live .d { width: 6px; height: 6px; border-radius: 50%; background: currentColor; animation: w50pulse 1.6s ease-in-out infinite; }
.w50-live.off { background: var(--amber-soft); color: var(--amber); }
@keyframes w50pulse { 50% { opacity: .35; } }
@media (prefers-reduced-motion: reduce) { .w50-live .d { animation: none; } }
.w50-steps li .det { margin-left: auto; font-size: 11px; color: var(--muted); font-weight: 400; font-variant-numeric: tabular-nums; }
.w50-steps li.now .det { color: var(--text-2); }
.w50-log { overflow-y: auto; }
.w50-recon { margin: 10px 0 0; padding: 9px 11px; border-radius: var(--r-ctl); background: var(--amber-soft);
  border: 1px solid color-mix(in srgb, var(--amber) 34%, var(--border)); font-size: 11.5px; color: var(--text-2); }
.w50-wait { display: flex; align-items: center; gap: 9px; margin-top: 12px; font-size: 12px; color: var(--text-2); }

/* the six steps */
.w50-steps { list-style: none; margin: 2px 0 12px; padding: 0; }
.w50-steps li { display: flex; align-items: center; gap: 9px; padding: 4px 0; font-size: 12.5px; color: var(--faint); }
.w50-steps li .g { width: 16px; height: 16px; border-radius: 50%; border: 1.5px solid var(--border-strong);
  flex: none; display: grid; place-items: center; font-size: 10px; }
.w50-steps li.done { color: var(--green-ink); }
.w50-steps li.done .g { border-color: var(--green); background: var(--green-soft); color: var(--green-ink); }
.w50-steps li.now { color: var(--text); font-weight: 600; }
.w50-steps li.now .g { border-color: var(--primary); border-top-color: transparent; animation: w50spin .9s linear infinite; }
@keyframes w50spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .w50-steps li.now .g { animation: none; border-top-color: var(--primary); } }

/* the log tail */
.w50-log { margin: 0 0 4px; padding: 9px 11px; border-radius: var(--r-ctl); background: var(--inset);
  border: 1px solid var(--border); font: 11px/1.6 var(--mono); font-feature-settings: normal; color: var(--text-2);
  max-height: 96px; overflow: hidden; white-space: pre; }
.w50-log .dim { color: var(--faint); }
.w50-log .ok { color: var(--green-ink); }

/* done */
.w50-done-row { display: flex; align-items: center; gap: 10px; padding: 11px 12px; border: 1px solid var(--border);
  border-radius: var(--r-ctl); background: var(--inset); margin-bottom: 12px; }
.w50-done-row .fic { width: 32px; height: 32px; border-radius: 8px; display: grid; place-items: center;
  background: var(--green-soft); color: var(--green-ink); flex: none; }
.w50-done-row b { display: block; font-size: 12.5px; }
.w50-done-row .m { font-size: 11.5px; color: var(--muted); font-family: var(--mono); font-feature-settings: normal; }
.w50-done-row .x { margin-left: auto; font: 11.5px var(--mono); color: var(--muted); }

/* failure */
.w50-fail { display: flex; gap: 10px; align-items: flex-start; margin: 2px 0 10px; }
.w50-fail .fic { width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center;
  background: var(--red-soft); color: var(--red); flex: none; font-weight: 700; }
.w50-fail h4 { margin: 2px 0 3px; font-size: 13.5px; }
.w50-fail p { margin: 0; font-size: 12px; color: var(--text-2); line-height: 1.5; }

/* the shipped form's fields, as a read-only summary inside the dialog */
.w50-kv { display: grid; grid-template-columns: 96px 1fr; gap: 7px 10px; margin: 0 0 10px; font-size: 12px; }
.w50-kv dt { color: var(--muted); }
.w50-kv dd { margin: 0; color: var(--text); }
.w50-kv dd.mono { font-family: var(--mono); font-size: 11.5px; font-feature-settings: normal; }
.w50-dlg .wform { margin: 0; }
.w50-dlg .fl { display: grid; grid-template-columns: 92px 1fr; gap: 8px; align-items: center; margin-bottom: 9px; }
.w50-dlg .fl > span:first-child { font-size: 12px; color: var(--muted); }
.w50-dlg .fl .field { display: flex; }
.w50-dlg .fl .field input { flex: 1; height: 32px; padding: 0 9px; border: 1px solid var(--btn-border);
  border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; }
.w50-dlg .fl .field input.mono { font-family: var(--mono); font-size: 11.5px; font-feature-settings: normal; }

@media (max-width: 700px) {
  .w50-dlg { top: auto; bottom: 0; left: 0; transform: none; width: 100%; max-width: none; max-height: 92vh;
    border-radius: 16px 16px 0 0; border-bottom: 0; }
  .w50-dlg .lh { height: 56px; position: relative; }
  .w50-dlg .lf .btn { height: 40px; }
  .w50-cmd { font-size: 11px; padding-right: 12px; }
  .w50-cmd .cp { position: static; display: block; margin-top: 8px; height: 32px; width: 100%; }
}`;

  const style = document.createElement("style");
  style.id = "w50css";
  style.textContent = CSS;
  document.head.appendChild(style);

  const svg = (d) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="${d}"/></svg>`;
  const CHECK = svg("m20 6-11 11-5-5");
  const WARN = svg("M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z");
  const X = svg("M18 6 6 18M6 6l12 12");
  const CMD = `curl -fsSL ${APP_URL}/api/worker/install.sh \\
  | sh -s -- --code ${CODE}`;

  const STEPS = [
    "Checking the machine",
    "Installing the worker",
    "Starting the worker",
    "Reaching it from this app",
    "Downloading the model",
    "Testing the connection",
  ];

  const FAIL = {
    "fail-docker": ["Docker isn't installed on that machine.",
      "The worker runs in Docker. Install Docker on it, then run the command again.", "Copy the command"],
    "fail-compose": ["Docker is there, but the compose plugin isn't.",
      "Install docker-compose-plugin (or Docker Desktop), then run the command again.", "Copy the command"],
    "fail-nvidia": ["No NVIDIA driver on that machine.",
      "Install the driver and reboot — the worker needs the GPU visible to Docker.", "Copy the command"],
    "fail-toolkit": ["The NVIDIA container toolkit is missing.",
      "Without nvidia-container-toolkit Docker can't see the GPU. Install it, then run the command again.", "Copy the command"],
    "fail-driver": ["That driver is too old.",
      "The worker needs 525.60.13 or newer; that machine reports 470.82.", "Copy the command"],
    "fail-port": ["Port 9001 is already in use on that machine.",
      "Stop what is using it, or run the command again with WHISPER_PORT=9011.", "Copy the command"],
    "fail-disk": ["That machine has 1.8 GB free; the worker needs 6 GB.",
      "Free some space, then run the command again.", "Copy the command"],
    "fail-firewall": ["The worker started, but this app can't reach it.",
      "Port 9001 is probably blocked: open it on that machine's firewall, or check that both machines are on the same network.", "Try again"],
    "fail-code": ["That code isn't valid any more.",
      "Codes last 30 minutes. Copy a new command from this window.", "Copy a new command"],
    "fail-cancelled": ["Setup was cancelled on that machine.",
      "Nothing was left behind — the installer rolls back. Run the command again if you want to retry.", "Copy the command"],
    "fail-lost": ["Lost contact with that machine.",
      `It may have gone to sleep or left the network. The worker, if it finished, is at ${HOST_URL}.`, "Try again"],
    "fail-mac-python": ["That Mac has Python 3.9.",
      "The worker needs 3.10 or newer. Install 3.11 with `brew install python@3.11`, then run the command again.", "Copy the command"],
    "fail-loopback": ["This app is only reachable on 127.0.0.1.",
      "A remote worker has to call this app back. Set WHISPER_BIND=0.0.0.0 (and an access token) and restart it, then run the command again.", "Copy the command"],
  };

  const head = (title, step) => `
    <div class="lh">
      <h3>${title}</h3>
      ${step ? `<span class="step">${step}</span>` : ""}
      <button type="button" class="iconbtn" aria-label="Close">${X}</button>
    </div>`;

  function body() {
    if (state === "choose")
      return `
      <div class="lb">
        <h4>How do you want to add a worker?</h4>
        <p class="sub">A worker is a machine that does the transcribing. It can be this one, or another one on your network.</p>
        <label class="w50-src on"><input type="radio" name="w50" checked>
          <span><b>Set up automatically</b><small>We print one command; the other machine installs the worker and calls back here.</small></span>
          <span class="eta">~10 min · PC GPU<br>~3 min · Mac</span></label>
        <label class="w50-src"><input type="radio" name="w50">
          <span><b>I already run a worker</b><small>Paste its URL and token — the same fields as today.</small></span></label>
        <button type="button" class="w50-link">Run this app on the worker machine itself → Set up this machine</button>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Cancel</button><span class="sp"></span>
        <button type="button" class="btn primary">Continue</button></div>`;

    if (state === "url")
      return `
      <div class="lb">
        <h4>Connect to a worker that is already running</h4>
        <p class="sub">The worker's URL, plus its token if it has one.</p>
        <dl class="w50-kv">
          <dt>Name</dt><dd>Studio PC</dd>
          <dt>Kind</dt><dd>Native worker · OpenAI-compatible</dd>
          <dt>URL</dt><dd class="mono">http://192.168.1.60:9001</dd>
          <dt>Worker token</dt><dd class="mono">saved 4f1c · leave empty to keep</dd>
        </dl>
        <p class="w50-note">${WARN}<span>The token travels in plain HTTP on your LAN unless the worker is behind TLS. Anyone on the network can read it.</span></p>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Back</button><span class="sp"></span>
        <button type="button" class="btn primary">Save worker</button></div>`;

    if (state === "machine")
      return `
      <div class="lb">
        <h4>Set up this machine</h4>
        <p class="sub">The worker runs here, in Docker, and this app talks to it on 127.0.0.1. Nothing to copy.</p>
        <ul class="w50-steps">
          <li class="done"><span class="g">${CHECK}</span>Docker is installed</li>
          <li><span class="g"></span>Download the worker image <span class="mono" style="margin-left:auto">1.2 GB</span></li>
          <li><span class="g"></span>Start it and download the model</li>
        </ul>
        <p class="w50-note">${WARN}<span>This Mac has no NVIDIA GPU: the worker runs on the CPU and is much slower (about 1× realtime). For speed, set up a PC with a GPU instead.</span></p>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Cancel</button><span class="sp"></span>
        <button type="button" class="btn primary">Start</button></div>`;

    if (state === "code")
      return `
      <div class="lb">
        <h4>Run this on the other machine</h4>
        <p class="sub">Ubuntu 22.04 or newer with an NVIDIA GPU, or a Mac with Python 3.10+.</p>
        <div class="w50-cmd"><button type="button" class="cp">Copy</button>${CMD.replace(/&/g, "&amp;").replace(/</g, "&lt;")}</div>
        <div class="w50-code"><span>Code</span><b>${CODE}</b><span class="exp">Expires in 29:41</span></div>
        <p class="w50-note">${WARN}<span>Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 minutes. Nothing leaves your network.</span></p>
        <div class="w50-wait"><span class="spin" aria-hidden="true"></span>Waiting for that machine…</div>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Cancel</button></div>`;

    if (state === "progress" || state === "reconnect") {
      const reconnecting = state === "reconnect";
      return `
      <div class="lb">
        <h4>${HOST}<span class="w50-live${reconnecting ? " off" : ""}" id="w50live"><span class="d"></span>${reconnecting ? "Reconnecting…" : "Live"}</span></h4>
        <p class="sub">Setting it up — you can close this window; it carries on.</p>
        <ul class="w50-steps" id="w50steps">
          ${STEPS.map((s2, i) => `<li class="" data-i="${i}"><span class="g"></span><span class="n">${s2}</span><span class="det" data-det="${i}"></span></li>`).join("")}
        </ul>
        <div class="w50-log" id="w50log" aria-hidden="true"></div>
        ${reconnecting ? `<p class="w50-recon" role="status">Lost contact with the app — retrying every 2 s. The setup carries on; nothing is lost.</p>` : ""}
      </div>
      <div class="lf"><span class="mono" style="font-size:11px;color:var(--muted)"><span id="w50step">step 1 of 6</span> · <span id="w50clock">0:00</span></span><span class="sp"></span>
        ${reconnecting ? "" : '<button type="button" class="btn ghost" id="w50play">▶ Play</button>'}
        <button type="button" class="btn ghost">Cancel</button></div>`;
    }

    if (state === "done")
      return `
      <div class="lb">
        <h4>Worker ready</h4>
        <p class="sub">It is in your list and healthy — this app will use it when the default is set.</p>
        <div class="w50-done-row">
          <span class="fic">${CHECK}</span>
          <span><b>${HOST}</b><span class="m">${HOST_URL} · RTX 3060 · 12 GB</span></span>
          <span class="x">23.8×</span>
        </div>
        <p class="w50-note">${WARN}<span>The worker answers over plain HTTP on your LAN. Keep it on a trusted network, or put it behind TLS.</span></p>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Close</button><span class="sp"></span>
        <button type="button" class="btn primary">Make it the default</button></div>`;

    if (state === "wait-mac-fw")
      return `
      <div class="lb">
        <h4>${HOST}</h4>
        <p class="sub">Setting it up — the Mac has one question for you.</p>
        <ul class="w50-steps">
          <li class="done"><span class="g">${CHECK}</span>Checking the machine</li>
          <li class="done"><span class="g">${CHECK}</span>Installing the worker</li>
          <li class="now"><span class="g"></span>Starting the worker</li>
          <li><span class="g"></span>Reaching it from this app</li>
        </ul>
        <p class="w50-note">${WARN}<span><b>Approve the prompt on that Mac.</b> macOS asks once whether “whisper-worker” may accept incoming connections. Without it this app can't reach it.</span></p>
      </div>
      <div class="lf"><button type="button" class="btn ghost">Cancel</button></div>`;

    const f = FAIL[state];
    if (f)
      return `
      <div class="lb">
        <div class="w50-fail"><span class="fic">!</span><div><h4>${f[0]}</h4><p>${f[1]}</p></div></div>
        ${state === "fail-code" ? `<div class="w50-code"><span>Code</span><b>${CODE}</b><span class="exp">Expires in 30:00</span></div>` : ""}
        ${state === "fail-firewall" || state === "fail-lost" ? `<div class="w50-log"><span class="dim">$ curl -s ${HOST_URL}/health</span>
<span class="dim">curl: (7) Failed to connect</span></div>` : ""}
      </div>
      <div class="lf"><button type="button" class="btn ghost">Close</button><span class="sp"></span>
        <button type="button" class="btn primary">${f[2]}</button></div>`;

    return `<div class="lb"><h4>?</h4></div><div class="lf"><span class="sp"></span><button class="btn">Close</button></div>`;
  }

  const titles = {
    choose: ["Add a worker", ""],
    url: ["Add a worker", ""],
    machine: ["Add a worker", ""],
    code: ["Add a worker", "Step 1 of 6"],
    progress: ["Add a worker", "Step 3 of 6"],
    done: ["Add a worker", ""],
  };
  const t = titles[state] || (state === "wait-mac-fw" ? ["Add a worker", "Step 3 of 6"] : ["Add a worker", ""]);

  const wrap = document.createElement("div");
  wrap.id = "w50dlg";
  wrap.innerHTML = `<div class="w50-back" aria-hidden="true"></div>
    <div class="w50-dlg" role="dialog" aria-modal="true" aria-labelledby="w50h">${head(t[0], t[1])}${body()}</div>`;
  document.body.appendChild(wrap);

  /* ---------- 50i · live progress: one poll every second, DOM patched in place ------------------ */
  const DETAIL = [
    () => "Docker 27.1 · compose v2.29 · driver 550.54 · 41 GB free",
    (p) => `${p}% · ${(0.012 * p).toFixed(1)} / 1.2 GB`,
    () => "worker listening on 0.0.0.0:9001",
    () => "paired · token issued",
    (p) => `${p}% · ${(0.04 * p).toFixed(1)} / 4.0 GB`,
    () => "23.8× · 6.4 s per minute of audio",
  ];
  const LOG = [
    "$ curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- --code KITE-7M42",
    "checking: docker ✓ compose ✓ driver 550.54 ✓ disk 41 GB ✓",
    "pulling image (1.2 GB)",
    "✓ image pulled",
    "✓ container started",
    "worker listening on 0.0.0.0:9001",
    "✓ paired — token issued",
    "downloading model (4.0 GB)",
    "✓ test transcription · 23.8×",
  ];

  function startLive() {
    const root = document.getElementById("w50steps");
    if (!root) return;
    const log = document.getElementById("w50log");
    const live = document.getElementById("w50live");
    const clock = document.getElementById("w50clock");
    const stepLabel = document.getElementById("w50step");
    const play = document.getElementById("w50play");

    let step = 0;        // 0-based
    let pct = 0;         // the current step's own progress
    let lines = 0;
    let elapsed = 0;
    let timer = null;

    const paint = () => {
      [...root.children].forEach((li, i) => {
        li.className = i < step ? "done" : i === step ? "now" : "";
        li.querySelector(".g").textContent = i < step ? "✓" : "";
        li.querySelector(".det").textContent = i === step ? DETAIL[i](pct) : "";
      });
      stepLabel.textContent = `step ${Math.min(step + 1, 6)} of 6`;
      const hstep = document.getElementById("w50hstep");
      if (hstep) hstep.textContent = `Step ${Math.min(step + 1, 6)} of 6`;
      clock.textContent = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;
      if (step >= STEPS.length) {
        live.className = "w50-live";
        live.innerHTML = '<span class="d"></span>Done';
        live.style.background = "var(--green-soft)";
      }
    };

    const addLine = () => {
      if (lines >= LOG.length || !log) return;
      log.textContent += (log.textContent ? "\n" : "") + LOG[lines++];
      log.scrollTop = log.scrollHeight;
    };

    const tick = () => {
      elapsed += 1;
      if (step >= STEPS.length) return;
      // one second = a 40 % slice of the current step
      pct = Math.min(100, pct + 40);
      if (pct >= 100) {
        step += 1;
        pct = 0;
        addLine();
        if (step === 2 || step === 4) addLine();
        if (step >= STEPS.length) {
          addLine();
          stop();
        }
      }
      paint();
    };

    const stop = () => {
      if (timer) clearInterval(timer);
      timer = null;
    };

    // A still for the sheet: jump to a step and freeze (no timer at all).
    const at = cfg.at;
    if (at) {
      step = Number(String(at).replace("s", "")) || 1;
      pct = cfg.atPct != null ? cfg.atPct : 60;
      elapsed = Number(cfg.atClock || 0);
      for (let i = 0; i < Math.min(step + 2, LOG.length); i++) addLine();
      paint();
      if (play) play.style.display = "none";
      return;
    }

    addLine();
    paint();
    timer = setInterval(tick, 1000);
    if (play)
      play.addEventListener("click", () => {
        stop();
        step = 0;
        pct = 0;
        lines = 0;
        elapsed = 0;
        if (log) log.textContent = "";
        addLine();
        paint();
        timer = setInterval(tick, 1000);
      });
    // `__D50.play()` restarts the sequence from the page (used by the captures).
    window.__D50play = () => {
      stop();
      step = 0; pct = 0; lines = 0; elapsed = 0;
      if (log) log.textContent = "";
      addLine(); paint();
      timer = setInterval(tick, 1000);
    };
  }

  if (state === "reconnect") {
    // a frozen snapshot of the same card: step 2, mid-install, polling dropped
    cfg.at = cfg.at || "s1";
    cfg.atPct = cfg.atPct != null ? cfg.atPct : 62;
    cfg.atClock = cfg.atClock || 48;
  }
  if (state === "progress" || state === "reconnect") startLive();

  window.__D50DONE = { state };
})();
