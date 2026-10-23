/**
 * Design proposal #37 — Text model card (P3.8 · S5). Injected prototype on the real console.
 * NOT production code. Nothing is written to the app: no settings save, no model call.
 *
 * The System → Wording tab's dashed "Text model" placeholder is replaced by the card; the
 * "Clean up" placeholder (#38) is left exactly as shipped.
 *
 *   window.__T = { state, mac }
 *
 *   state: "lm"       LM Studio detected, model chosen, Test ok          (default, the loaded state)
 *          "models"   the model picker open (search + rows) — same state as "lm" plus the popover
 *          "nomodel"  LM Studio running, no instruct model loaded
 *          "none"     nothing detected on this machine
 *          "cuda"     Built-in selected on the Linux/CUDA machine (not available, VRAM reason)
 *          "mac"      Built-in selected on the Mac, installed
 *          "macdl"    Built-in selected on the Mac, not downloaded yet (~2 GB)
 *          "cloud"    Cloud selected, cloud clean-up not allowed yet
 *          "cloudon"  Cloud allowed + provider/model chosen + Test ok
 *          "fail"     Test failed
 *   mac:   true forces the Mac wording in the Built-in panel (used by the sheet only)
 *
 * EVERY model name, latency and size below is SAMPLE DATA.
 */
(function () {
  const O = Object.assign({ state: "lm", mac: false }, window.__T || {});
  const page = document.getElementById("stpanel-text");
  if (!page) return;

  const CSS = `
/* ---- #37 text model card ---- */
.tmseg { padding: 11px 13px; border-bottom: 1px solid var(--row); }
.tmseg .seg button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; }
.tmodel .fbar .cbtns { display: flex; gap: 8px; margin-left: auto; }
.tmodel .fbar .cbtns .btn { margin-left: 0; }
.tmdot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
.tmdot.ok { background: var(--green); }
.tmdot.off { box-shadow: inset 0 0 0 1.5px var(--faint); }
.tmdot.na { box-shadow: inset 0 0 0 1.5px var(--faint); background: linear-gradient(to top right, transparent calc(50% - 1px), var(--faint) calc(50% - 1px), var(--faint) calc(50% + 1px), transparent calc(50% + 1px)); }
/* on the blue pill the dot must not be colour-on-colour: white keeps all three states legible */
.seg button[aria-pressed=true] .tmdot.ok { background: var(--on-primary); }
.seg button[aria-pressed=true] .tmdot.off { box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--on-primary) 80%, transparent); }
.seg button[aria-pressed=true] .tmdot.na { box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--on-primary) 80%, transparent); background: linear-gradient(to top right, transparent calc(50% - 1px), var(--on-primary) calc(50% - 1px), var(--on-primary) calc(50% + 1px), transparent calc(50% + 1px)); }
.tm .field { width: 320px; max-width: 100%; }
.tm .field input { font-family: var(--mono); font-feature-settings: normal; }
.tm .pkf { width: 320px; max-width: 100%; }
.tmst { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: var(--green-ink); white-space: nowrap; }
.tmst.off { color: var(--faint); font-weight: 500; }
.tm .sub { font-size: 11.5px; color: var(--muted); }
.tmnote { display: flex; align-items: flex-start; gap: 9px; margin: 11px 13px 12px; padding: 10px 12px; border-radius: var(--r-ctl); background: var(--inset); border: 1px solid var(--border); font-size: 12.5px; color: var(--text-2); }
.tmnote > svg { flex: none; margin-top: 1px; color: var(--muted); }
.tmnote b { display: block; margin-bottom: 2px; font-weight: 600; color: var(--text); }
.tmnote .tmlinks { display: flex; gap: 14px; margin-top: 8px; }
.tmnote .link { border: 0; background: none; padding: 0; font-size: 12.5px; cursor: pointer; }
.tmwarn { margin: 11px 13px 0; padding: 10px 12px; border-radius: var(--r-ctl); background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 34%, var(--border)); font-size: 12.5px; color: var(--text-2); }
.tmwarn b { display: flex; align-items: center; gap: 7px; font-weight: 600; color: var(--text); }
.tmwarn b svg { color: var(--amber); flex: none; }
.tmwarn p { margin: 5px 0 0; }
.tmallow { display: flex; align-items: center; gap: 8px; margin-top: 9px; flex-wrap: wrap; }
.tmallow .sw2 { width: 40px; }
.tmallow .lab { font-size: 12.5px; font-weight: 600; }
.tmallow .sub { flex-basis: 100%; }
.tmodel .btn.soft { background: var(--primary-soft); border-color: var(--soft-btn-border); color: var(--primary); }
.tmodel .btn.soft:hover:not(:disabled) { background: color-mix(in srgb, var(--primary) 14%, var(--surface)); border-color: var(--primary); }
@media (max-width: 700px) {
  .tmseg .seg { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; width: 100%; }
  .tmseg .seg button { height: 36px; padding: 0 8px; }
  .tmodel .fbar .cbtns { width: 100%; }
  .tmodel .fbar .cbtns .btn { flex: 1; height: 36px; }
  .tm .field, .tm .pkf { width: 100%; }
  .tm dd { flex-wrap: wrap; }
  .tm .pkwrap { flex: 1 1 100%; }
  .tm .sub { flex-basis: 100%; }
  .tm .field, .tm .pkf { height: 36px; }
  .tmst { font-size: 12px; }
}
`;

  const st = document.createElement("style");
  st.id = "tm-css";
  if (!document.getElementById("tm-css")) document.head.appendChild(st);
  st.textContent = CSS;

  const svg = (d, cls) =>
    `<svg class="i${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const CHEV = svg("m6 9 6 6 6-6", "chev");
  const dot = (k) => `<span class="tmdot ${k}" aria-hidden="true"></span>`;
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  /* ---------------------------------------------------------------- source list per state */
  const SRC = [
    { id: "lmstudio", label: "LM Studio" },
    { id: "ollama", label: "Ollama" },
    { id: "builtin", label: "Built-in" },
    { id: "cloud", label: "Cloud" },
  ];
  const DOTS = {
    lm: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "off" },
    models: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "off" },
    nomodel: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "off" },
    none: { lmstudio: "off", ollama: "off", builtin: "na", cloud: "off" },
    fail: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "off" },
    cuda: { lmstudio: "off", ollama: "ok", builtin: "na", cloud: "off" },
    mac: { lmstudio: "off", ollama: "off", builtin: "ok", cloud: "off" },
    macdl: { lmstudio: "off", ollama: "off", builtin: "off", cloud: "off" },
    cloud: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "off" },
    cloudon: { lmstudio: "ok", ollama: "off", builtin: "na", cloud: "ok" },
  };
  const SEL = {
    lm: "lmstudio", models: "lmstudio", nomodel: "lmstudio", none: "lmstudio", fail: "lmstudio",
    cuda: "builtin", mac: "builtin", macdl: "builtin", cloud: "cloud", cloudon: "cloud",
  };
  const WORD = { ok: "detected", off: "not running", na: "not available on this machine" };

  function segHTML(sel, dots) {
    return (
      `<div class="seg" role="group" aria-label="Text model source">` +
      SRC.map((s) => {
        const d = dots[s.id];
        return `<button type="button" aria-pressed="${s.id === sel}" aria-label="${s.label}, ${WORD[d]}">${s.label}${dot(d)}</button>`;
      }).join("") +
      `</div>`
    );
  }

  const rowBase = (url, on) =>
    `<dt>Base URL</dt><dd><span class="field"><input value="${url}" readonly aria-label="Base URL"></span>` +
    `<span class="tmst${on ? "" : " off"}">${dot(on ? "ok" : "off")}${on ? "Running" : "Not running"}</span></dd>`;

  const rowModel = (id, sub, disabled, pop) =>
    `<dt>Model</dt><dd><div class="pkwrap"><button type="button" class="pkf"${disabled ? " disabled" : ` aria-haspopup="listbox" aria-expanded="${!!pop}" aria-label="Text model: ${id}"`}>` +
    `<span class="pid${disabled ? " ph" : ""}">${id}</span>${CHEV}</button>${pop ? POP : ""}</div>` +
    (sub ? `<span class="sub">${sub}</span>` : "") +
    `</dd>`;

  const POP =
    `<div class="pkpop" role="dialog" aria-label="Text models">` +
    `<div class="pks">${svg("M11 4a7 7 0 1 0 4.2 12.6L21 21", "")}<input value="qwen" aria-label="Search models" placeholder="Search models…"><kbd>↑↓ Enter Esc</kbd></div>` +
    `<ul class="pkl" role="listbox" aria-label="Text models">` +
    [
      ["qwen2.5-7b-instruct", "Qwen2.5 7B Instruct", "32k · 4.7 GB", true, true],
      ["qwen2.5-3b-instruct", "Qwen2.5 3B Instruct", "32k · 2.1 GB", false, true],
      ["qwen2.5-14b-instruct", "Qwen2.5 14B Instruct", "32k · 9.0 GB", false, false],
      ["qwen2.5-7b-instruct-1m", "Qwen2.5 7B Instruct 1M", "1M · 4.7 GB", false, false],
    ]
      .map(
        ([id, name, meta, sel, loaded], i) =>
          `<li role="option" aria-selected="${sel}" class="${i === 0 ? "act" : ""}">` +
          `<span class="ck">${sel ? "✓" : ""}</span>` +
          `<div class="t"><b><span>${id}</span>${loaded ? '<em class="recbadge">Loaded</em>' : ""}</b><small>${name}</small></div>` +
          `<span class="m">${meta}</span></li>`,
      )
      .join("") +
      `</ul>` +
    `<div class="pkft">4 models · read from LM Studio<button type="button">Refresh</button></div>` +
    `</div>`;

  /* ---------------------------------------------------------------- one card per state */
  function card() {
    const s = O.state;
    const sel = SEL[s];
    const dots = DOTS[s];
    let pill = `<span class="pill ok">${dot("ok")}Ready</span>`;
    let body = "";
    let foot = "";
    let hint = "Clean up sends the transcript lines to this model. Nothing else leaves this machine.";

    if (s === "lm" || s === "models" || s === "fail") {
      body =
        `<dl class="kv tm">` +
        rowBase("http://localhost:1234/v1", true) +
        rowModel("qwen2.5-7b-instruct", "32k context · 4.7 GB · loaded", false, s === "models") +
        `</dl>`;
      foot =
        s === "fail"
          ? `<span class="msg err">✗ No answer from localhost:1234 — is the local server on?</span>`
          : `<span class="msg ok">✓ Works · 0.8 s</span>`;
      if (s === "fail") pill = `<span class="pill bad">Test failed</span>`;
    } else if (s === "nomodel") {
      /* LM Studio answers but has no instruct model loaded. */
      pill = `<span class="pill warn">Needs a model</span>`;
      body =
        `<dl class="kv tm">` +
        rowBase("http://localhost:1234/v1", true) +
        rowModel("No model loaded", "Load an instruct model in LM Studio, then Refresh.", true) +
        `</dl>`;
      foot = `<span class="msg">No model to test yet.</span>`;
    } else if (s === "none") {
      pill = `<span class="pill neutral">Not set up</span>`;
      body =
        `<dl class="kv tm">` +
        rowBase("http://localhost:1234/v1", false) +
        rowModel("—", "", true) +
        `</dl>` +
        `<div class="tmnote">${svg("M12 16v-4M12 8h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "")}` +
        `<div><b>Nothing is running on this machine</b>Start LM Studio or Ollama — Whisper ASR looks for both automatically. ` +
        `The built-in model runs on the Mac only.</div></div>`;
      foot = `<span class="msg">No text model found.</span>`;
      hint = "";
    } else if (s === "cuda") {
      pill = `<span class="pill neutral">Not available here</span>`;
      body =
        `<div class="tmnote">${svg("M12 16v-4M12 8h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "")}` +
        `<div><b>Built-in runs on the Mac</b>This machine transcribes on the GPU worker, and Whisper already uses its 8 GB of VRAM — ` +
        `a text model there would push Whisper out.` +
        `<div class="tmlinks"><button type="button" class="link">Use LM Studio</button><button type="button" class="link">Use Ollama</button></div></div></div>`;
      foot = "";
      hint = "";
    } else if (s === "mac" || s === "macdl") {
      const installed = s === "mac";
      pill = installed ? `<span class="pill ok">${dot("ok")}Ready</span>` : `<span class="pill neutral">Not downloaded</span>`;
      body =
        `<dl class="kv tm">` +
        `<dt>Model</dt><dd><span class="pid" style="font:500 12px var(--mono);font-feature-settings:normal">qwen2.5-3b-instruct</span>` +
        `<span class="sub">${installed ? "installed · 2.1 GB · MLX" : "2.1 GB · MLX"}</span></dd>` +
        `<dt>Runs on</dt><dd><span class="sub">this Mac · Apple M4 · loaded when needed</span></dd>` +
        `</dl>`;
      foot = installed ? `<span class="msg ok">✓ Works · 0.6 s</span>` : `<span class="msg">One-time download · 2.1 GB</span>`;
      hint = "Loaded when a clean-up starts and unloaded after 5 minutes idle, so it doesn't hold memory.";
    } else if (s === "cloud" || s === "cloudon") {
      const on = s === "cloudon";
      pill = on ? `<span class="pill ok">${dot("ok")}Ready · cloud</span>` : `<span class="pill neutral">Off</span>`;
      body =
        `<div class="tmwarn"><b>${svg("M12 9v4M12 17h.01M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z", "")}The transcript text leaves this machine</b>` +
        `<p>Lines are sent to the provider below. Audio stays here, and the original transcript is kept.</p>` +
        `<div class="tmallow"><span class="sw2"><input type="checkbox"${on ? " checked" : ""} aria-label="Allow cloud clean-up"><i></i></span><span class="lab">Allow cloud clean-up</span>` +
        `<span class="sub">You'll be asked before every clean-up.</span></div></div>` +
        `<dl class="kv tm" style="margin-top:11px">` +
        `<dt>Provider</dt><dd><select class="sel" aria-label="Cloud provider"${on ? "" : " disabled"}><option>OpenAI</option><option>Anthropic</option></select>` +
        `<span class="sub">${on ? "key saved · tested 2 h ago" : "a saved key is needed"}</span></dd>` +
        rowModel(on ? "gpt-4o-mini" : "Choose a provider first", on ? "128k context · about $0.001 per clean-up" : "", !on) +
        `</dl>`;
      foot = on ? `<span class="msg ok">✓ Works · 1.9 s</span>` : `<span class="msg">Cloud clean-up is off.</span>`;
      hint = "Your provider key is used. Nothing is sent until you allow it here and confirm each clean-up.";

    }

    const testDisabled = !(s === "lm" || s === "models" || s === "fail" || s === "mac" || s === "cloudon");
    const refresh = s !== "cuda";
    const download = s === "macdl";
    const footHTML = foot || download
      ? `<div class="fbar">${foot}<span class="cbtns">` +
        (download ? `<button type="button" class="btn sm soft dl">Download</button>` : "") +
        (testDisabled ? "" : `<button type="button" class="btn sm">Test</button>`) +
        (refresh ? `<button type="button" class="btn sm ghost">Refresh</button>` : "") +
        `</span></div>`
      : "";

    return (
      `<section class="card tmodel" id="tmcard" aria-labelledby="h-tmodel">` +
      `<div class="ch"><h2 id="h-tmodel">Text model</h2><span class="note left">cleans up and translates a transcript</span>` +
      `<span class="end">${pill}</span></div>` +
      `<div class="tmseg">${segHTML(sel, dots)}</div>` +
      body +
      footHTML +
      (hint ? `<div class="hint top">${hint}</div>` : "") +
      `</section>`
    );
  }

  /* ---------------------------------------------------------------- mount, and survive re-renders */
  function apply() {
    const side = page.querySelector(".voc-side");
    if (!side) return;
    const deck = side.querySelector("#h-tmodel");
    const holder = deck && deck.closest(".deck");
    if (!holder) {
      // already replaced: keep the card, drop any duplicate
      const extra = side.querySelectorAll("#tmcard");
      if (extra.length > 1) [...extra].slice(1).forEach((n) => n.remove());
      return;
    }
    const tpl = document.createElement("div");
    tpl.innerHTML = card();
    holder.replaceWith(tpl.firstElementChild);
  }
  apply();
  let n = 0;
  const iv = setInterval(() => {
    apply();
    if (++n > 120) clearInterval(iv);
  }, 400);
})();
