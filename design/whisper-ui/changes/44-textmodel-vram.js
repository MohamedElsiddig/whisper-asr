/**
 * Change 44 (proposed) — the Built-in panel of the Text model card, decided by the card's VRAM.
 * Review only: not imported by the app; this is the markup for the build agent.
 *
 *   window.__D44 = { state: "installed", data: { gpu, totalGB, whisperGB, kind, runtime, … } }
 *
 * States: notdownloaded · downloading · dlfail · installed · loaded · busy · confirm · swapoff ·
 *         vramerr · room · sevenb · toosmall · unknown · mac
 *
 * Placement: inside the real `#tmcard` (System → Wording). The card's own React children are hidden, and
 * this block is appended to the card element itself — never beside React-managed siblings (a re-render
 * would move it). The status pill is a node appended to `.ch .end`, with the React pill hidden by CSS.
 * Every number below is sample data except the ones the caller passes in `data` (the live worker's).
 */
(function () {
  const cfg = window.__D44 || {};
  const state = typeof cfg === "string" ? cfg : cfg.state || "installed";
  const D = (typeof cfg === "object" && cfg.data) || {};
  const card = document.querySelector("#tmcard");
  if (!card) return;

  // Real machine unless the caller simulates another card.
  const d = {
    gpu: D.gpu || "NVIDIA GeForce RTX 4070 Laptop GPU",
    kind: D.kind || "VRAM", // "VRAM" (CUDA) | "unified memory" (Mac)
    totalGB: D.totalGB != null ? D.totalGB : 8.0,
    whisper: D.whisper || "large-v3-turbo",
    whisperGB: D.whisperGB != null ? D.whisperGB : 1.5,
    runtime: D.runtime || "llama.cpp",
    needGB: 4.5,
  };

  const M = {
    small: { id: "qwen2.5-3b-instruct", size: "1.9 GB", peak: "2.8 GB" },
    large: { id: "qwen2.5-7b-instruct", size: "4.7 GB", peak: "5.2 GB" },
  };
  const model = state === "sevenb" ? M.small : M.small;

  /** state → what the panel draws. `tick`: on | off | na (not needed) | none */
  function view() {
    switch (state) {
      case "notdownloaded":
        return { band: "swap", installed: false, pill: ["warn", "Not downloaded"], tick: "on", act: ["Download", false] };
      case "downloading":
        return { band: "swap", installed: false, pill: ["warn", "Downloading 42%"], tick: "on", act: ["Cancel", true], prog: 42 };
      case "dlfail":
        return { band: "swap", installed: false, pill: ["bad", "Download failed"], tick: "on", act: ["Retry download", false], err: "Download failed — the file didn't match its checksum." };
      case "installed":
        return { band: "swap", installed: true, loaded: false, pill: ["ok", "Ready"], tick: "on" };
      case "loaded":
        return { band: "swap", installed: true, loaded: true, pill: ["ok", "Ready · loaded"], tick: "on", tested: "✓ Works · 1.2 s" };
      case "busy":
        return { band: "swap", installed: true, loaded: true, pill: ["ok", "Ready · loaded"], tick: "on", busy: true };
      case "confirm":
        return { band: "swap", installed: true, pill: ["ok", "Ready"], tick: "off", confirm: true };
      case "swapoff":
        return { band: "swap", installed: true, pill: ["ok", "Ready"], tick: "off", warn: true };
      case "vramerr":
        return { band: "swap", installed: true, pill: ["bad", "Not enough VRAM"], tick: "off", fix: true };
      case "room":
        return { band: "room", installed: true, pill: ["ok", "Ready"], tick: "na", total: 12.0, gpu: "NVIDIA GeForce RTX 3060" };
      case "sevenb":
        return { band: "room", installed: true, pill: ["ok", "Ready"], tick: "na", total: 12.0, sevenb: true, gpu: "NVIDIA GeForce RTX 3060" };
      case "toosmall":
        return { band: "off", pill: ["neutral", "Not available"], total: 4.0, gpu: "NVIDIA GeForce GTX 1650" };
      case "unknown":
        return { band: "unknown", pill: ["neutral", "Not available"] };
      case "mac":
        return { band: "room", installed: true, pill: ["ok", "Ready"], tick: "na", total: 24.0, mac: true };
      default:
        return { band: "swap", installed: true, pill: ["ok", "Ready"], tick: "on" };
    }
  }
  const v = view();
  const totalGB = v.total != null ? v.total : d.totalGB;
  const kind = v.mac ? "unified memory" : d.kind;
  const gpu = v.band === "unknown" ? "—" : v.mac ? "Apple M4 Pro" : v.gpu || d.gpu;
  const runtime = v.mac ? "MLX" : d.runtime;
  const gb = (n) => n.toFixed(1);

  const verdict = {
    swap: `fits if Whisper is unloaded`,
    room: `both models fit`,
    off: `too small for the clean-up model`,
    unknown: `this worker does not report its memory`,
  }[v.band];

  const svg = (id) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#${id}"></use></svg>`;

  // ---------- rows
  const memLine =
    v.band === "unknown"
      ? `<span class="sub tmsub">The GPU worker does not report its memory.</span>`
      : `<span class="sub tmsub">${gb(totalGB)} GB ${kind} · ${verdict}</span>`;

  const modelRow = () => {
    if (v.band === "off" || v.band === "unknown") return "";
    let select = `<select id="p44-model" class="sel" aria-label="Built-in model">
        <option>${model.id}</option>
        ${v.sevenb ? `<option disabled>qwen2.5-7b-instruct (needs 16 GB ${kind})</option>` : `<option>qwen2.5-7b-instruct</option>`}
      </select>`;
    // right-hand slot: not downloaded → Download / Cancel / Retry; installed → status dot
    let right = "";
    if (v.act) {
      right = `<button type="button" class="btn sm p44act${v.act[1] ? " ghost" : ""}">${v.act[0]}</button>`;
    } else if (v.loaded) {
      right = `<span class="tmst p44act"><span class="tmdot ok" aria-hidden="true"></span>Loaded</span>`;
    } else {
      right = `<span class="tmst off p44act"><span class="tmdot off" aria-hidden="true"></span>Not loaded</span>`;
    }
    const facts = `${model.size} on disk · ${model.peak} when loaded · ${runtime}`;
    const prog = v.prog
      ? `<span class="p44prog"><span class="pbar" role="progressbar" aria-label="Built-in model download" aria-valuenow="${v.prog}" aria-valuemin="0" aria-valuemax="100"><i style="width:${v.prog}%"></i></span>
         <span class="sub">${v.prog}% · 0.8 / ${model.size}</span></span>`
      : "";
    const err = v.err ? `<span class="merr" role="alert">${v.err}</span>` : "";
    const sevenb = v.sevenb ? `<span class="sub tmsub">7B needs 16 GB ${kind} — this card has ${gb(totalGB)} GB.</span>` : "";
    return `<dt><label for="p44-model">Model</label></dt>
      <dd>${select}${right}<span class="sub tmsub">${facts}</span>${sevenb}${prog}${err}</dd>`;
  };

  // ---------- the swap tick
  const tickBlock = () => {
    if (v.band === "off" || v.band === "unknown") return "";
    const on = v.tick === "on";
    const na = v.tick === "na";
    const why = na
      ? `Not needed — this card holds both models.`
      : on
        ? `Whisper gives back ${gb(d.whisperGB)} GB while the clean-up runs; the next transcription reloads it (about 4 s).`
        : `Whisper stays loaded — ${gb(d.whisperGB)} GB of this card's ${gb(totalGB)} GB.`;
    return `<div class="p44tick${na ? " na" : ""}">
      <label class="p44t">
        <span class="sw2"><input type="checkbox"${on ? " checked" : ""}${na ? " disabled" : ""} aria-label="Unload Whisper while cleaning up"><i aria-hidden="true"></i></span>
        <span class="p44tl">Unload Whisper while cleaning up</span>
      </label>
      <p class="p44why">${why}</p>
    </div>`;
  };

  const confirmBlock = () =>
    v.confirm
      ? `<div class="confirm" role="alertdialog" aria-labelledby="p44c">
          <p id="p44c">Cleaning up needs Whisper's ${gb(d.whisperGB)} GB. With this off, a clean-up can fail with "Not enough VRAM".</p>
          <div class="cbtns"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm primary">Use anyway</button></div>
        </div>`
      : "";

  const warnBlock = () =>
    v.warn
      ? `<div class="p44warn" role="status">${svg("i-alert")}<span>Whisper will not be unloaded. A clean-up may fail with "Not enough VRAM".</span>
          <button type="button" class="link p44link">Turn it back on</button></div>`
      : "";

  const fixBlock = () =>
    v.fix
      ? `<div class="p44fix" role="alert">${svg("i-alert")}
          <div><b>Not enough VRAM to load the clean-up model.</b><span>Whisper holds ${gb(d.whisperGB)} GB of this card's ${gb(totalGB)} GB.</span></div>
          <button type="button" class="btn sm primary">Turn on Unload Whisper</button>
        </div>`
      : "";

  const noteBlock = () => {
    if (v.band === "off")
      return `<div class="tmnote">${svg("i-alert")}<div><b>Not available on this card</b>
        The clean-up model needs ${gb(d.needGB)} GB of ${kind}; this card has ${gb(totalGB)} GB.
        <div class="tmlinks"><button type="button" class="link">Use LM Studio</button><button type="button" class="link">Use Ollama</button></div>
      </div></div>`;
    if (v.band === "unknown")
      return `<div class="tmnote">${svg("i-alert")}<div><b>Not available here</b>
        This GPU worker does not report its memory, so the clean-up model can't be sized.
        <div class="tmlinks"><button type="button" class="link">Use LM Studio</button><button type="button" class="link">Use Ollama</button></div>
      </div></div>`;
    return "";
  };

  const footer = () => {
    if (v.band === "off" || v.band === "unknown") return "";
    const msg = v.tested
      ? `<span class="msg ok">${v.tested}</span>`
      : v.busy
        ? `<span class="msg">The GPU is transcribing right now — clean up when the job finishes.</span>`
        : `<span class="msg"></span>`;
    return `<div class="fbar">${msg}<span class="cbtns">
        <button type="button" class="btn sm"${v.busy || !v.installed ? " disabled" : ""}>Test</button>
        <button type="button" class="btn sm ghost">Refresh</button>
      </span></div>
      <div class="hint top">Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.</div>`;
  };

  const root = document.createElement("div");
  root.className = "p44";
  root.id = "p44";
  root.innerHTML = `<dl class="kv tm">
      <dt>This card</dt>
      <dd><span class="p44gpu">${gpu}</span>${memLine}</dd>
      ${modelRow()}
    </dl>
    ${tickBlock()}${confirmBlock()}${warnBlock()}${fixBlock()}${noteBlock()}${footer()}`;

  // ---------- style (scoped to this block)
  let style = document.getElementById("p44-css");
  if (!style) {
    style = document.createElement("style");
    style.id = "p44-css";
    document.head.appendChild(style);
  }
  style.textContent = `
/* change 44 — hide the card's own panel/footer while the prototype block is in place */
#tmcard.p44-on > :not(.ch):not(.tmseg):not(.p44){ display:none !important; }
#tmcard.p44-on .ch .end > .pill:not(#p44pill){ display:none !important; }
.p44{display:block}
.p44 .kv{border-top:0}
.p44 .kv dt{align-items:flex-start;padding-top:10px}
.p44gpu{font-weight:600;color:var(--text);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.p44 .tmsub{flex-basis:100%;margin-top:1px;line-height:1.45}
.p44 .sel{max-width:260px}
.p44 .p44act{margin-left:auto}
.p44 .kv dd .tmst.p44act{margin-left:auto}
.p44prog{flex-basis:100%;display:block;margin:2px 0 0}
.p44prog .pbar{display:block;margin-top:4px}
.p44prog .sub{display:block;margin-top:5px;font-feature-settings:"tnum" 1}
.p44 .merr{flex-basis:100%;color:var(--red);font-size:12px;font-weight:600}
/* the swap tick */
.p44tick{padding:11px 13px 12px;border-bottom:1px solid var(--row)}
.p44t{display:flex;align-items:center;gap:10px;cursor:pointer;min-height:32px}
.p44t .sw2{margin-left:-8px}
.p44tl{font-size:12.5px;font-weight:600;color:var(--text)}
.p44why{margin:2px 0 0 44px;font-size:11.5px;line-height:1.5;color:var(--muted)}
.p44tick.na .p44tl{color:var(--muted);font-weight:500}
.p44tick.na .sw2 i{background:var(--border)}
.p44tick.na .sw2 input{cursor:not-allowed}
.p44tick.na .p44t{cursor:default}
/* persistent "swap is off" line */
.p44warn{display:flex;align-items:center;gap:8px;margin:0 13px 11px;padding:9px 11px;border-radius:var(--r-ctl);
  background:var(--amber-soft);border:1px solid color-mix(in srgb,var(--amber) 34%,var(--border));font-size:12px;color:var(--text-2)}
.p44warn svg{color:var(--amber);flex:none}
.p44link{margin-left:auto;border:0;background:none;padding:6px 2px;min-height:32px;display:inline-flex;align-items:center;font-size:12px;cursor:pointer;white-space:nowrap}
/* not-enough-VRAM block: red, with the fix as the only action */
.p44fix{display:flex;align-items:flex-start;gap:10px;margin:0 13px 11px;padding:10px 12px;border-radius:var(--r-ctl);
  background:var(--red-soft);border:1px solid color-mix(in srgb,var(--red) 35%,var(--border));font-size:12px;color:var(--text-2)}
.p44fix>svg{color:var(--red);flex:none;margin-top:1px}
.p44fix b{display:block;font-weight:600;color:var(--text)}
.p44fix .btn{margin-left:auto;flex:none}
.p44 .confirm{margin:0 13px 11px}
.p44 .tmnote{margin:11px 13px 12px}
.p44 .fbar .msg{flex:1 1 240px}
.p44 .fbar .btn{margin-left:0}
.p44 .fbar .cbtns{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
/* phone */
@media (max-width:700px){
  .p44 .kv dt{padding-top:11px}
  .p44 .sel{max-width:none;width:100%;height:40px;font-size:14px;background-position:calc(100% - 13px) 18px,calc(100% - 9px) 18px}
  .p44t{min-height:44px;gap:11px}
  .p44t .sw2{width:48px;height:44px}
  .p44why{margin-left:0;margin-top:6px}
  .p44warn{flex-wrap:wrap;row-gap:6px}
  .p44warn .p44link{margin-left:0;min-height:44px}
  .p44fix{flex-wrap:wrap;row-gap:9px}
  .p44fix .btn{margin-left:0;width:100%;height:36px}
}
`;
  if (!document.getElementById("p44pillcss")) {
    const s2 = document.createElement("style");
    s2.id = "p44pillcss";
    s2.textContent = `#p44pill.p44live::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--green-ink);display:inline-block;flex:none}`;
    document.head.appendChild(s2);
  }

  // ---------- mount: hide React's panel, append our block to the card itself
  card.classList.add("p44-on");
  card.classList.toggle("p44-ok", v.band === "swap" || v.band === "room");
  const old = document.getElementById("p44");
  if (old) old.remove();
  card.appendChild(root);

  // the status pill: appended inside the header's right-hand slot, React's own pill hidden by CSS
  const end = card.querySelector(".ch .end") || card.querySelector(".ch");
  const oldPill = document.getElementById("p44pill");
  if (oldPill) oldPill.remove();
  const pill = document.createElement("span");
  pill.id = "p44pill";
  pill.className = `pill ${v.pill[0]}${v.pill[0] === "ok" ? " p44live" : ""}`;
  pill.textContent = v.pill[1];
  end.appendChild(pill);

  // Built-in's seg dot reads eligible (the backend still says "Mac only" until the build lands).
  if ((v.band === "swap" || v.band === "room") && !document.getElementById("p44-dot")) {
    const s3 = document.createElement("style");
    s3.id = "p44-dot";
    s3.textContent = `#tmcard.p44-ok .tmseg .seg button[aria-pressed=true] .tmdot.na{
      background:var(--green);box-shadow:none}
      [data-theme=dark] #tmcard.p44-ok .tmseg .seg button[aria-pressed=true] .tmdot.na{background:var(--green)}`;
    document.head.appendChild(s3);
  }
})();
