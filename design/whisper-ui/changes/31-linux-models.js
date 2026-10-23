/**
 * Design proposal #31 (Linux / CUDA worker parity) — live-app injection for the review captures.
 * NOT production code. Runs against the real console: reads the real /api/health + /api/settings,
 * then re-renders the four regions with the app's own classes.
 *
 * Opt in per change, so each capture shows exactly one change:
 *   window.__LM = { a:1, b:1, c:1, d:1, state:"installed" }
 *   state: "installed" | "missing" | "downloading" | "failed" | "vram"
 *   measured: { turbo: 4.2, large: 7.0 }  // seconds, only when a real measurement exists (SAMPLE in the review)
 */
(async () => {
  const O = Object.assign({ a: 0, b: 0, c: 0, d: 0, state: "installed", measured: null, offline: 0 }, window.__LM || {});
  const real = O.state === "installed";
  const sample = (txt) => `<span style="display:inline-flex;align-items:center;height:17px;padding:0 6px;border-radius:999px;background:var(--inset);border:1px solid var(--border-strong);color:var(--faint);font:600 9.5px var(--mono);letter-spacing:.06em">${txt}</span>`;

  // ---------------------------------------------------------------- real data
  let health = null, settings = null;
  try { health = await (await fetch("/api/health")).json(); } catch { /* offline */ }
  try { settings = await (await fetch("/api/settings")).json(); } catch { /* offline */ }
  const w = health && health.worker;
  const models = (w && w.models) || [];
  const pick = (k, def) => models.find((m) => m.key === k) || def;
  const turbo = pick("turbo", { key: "turbo", model_id: "large-v3-turbo", size_bytes: 1621666023, installed: true, loaded: false });
  const large = pick("large-v3", { key: "large-v3", model_id: "large-v3", size_bytes: 3090839313, installed: true, loaded: true });
  const finalModel = (settings && settings.final_model) || "large-v3";
  const liveModel = (settings && settings.live_model) || "turbo";
  const gb = (b) => `${(b / 1e9).toFixed(1)} GB`;
  const META = {
    turbo: { label: "Turbo", speed: "fast · ~35–45× realtime", size: 1621666023 },
    "large-v3": { label: "Large-v3", speed: "more accurate, slower · ~10–15×", size: 3090839313 },
  };

  // ---------------------------------------------------------------- new CSS (proposal)
  const st = document.createElement("style");
  st.id = "lm31";
  st.textContent = `
.models .fold code { color: var(--text-2); }
.mem { display: inline-flex; align-items: center; gap: 5px; height: 18px; padding: 0 7px; border-radius: var(--r-pill);
       border: 1px solid var(--border); background: var(--inset); font-size: 10.5px; font-weight: 600; color: var(--muted); white-space: nowrap; }
.mem .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--green); flex: none; }
.mvram { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px 10px; flex-wrap: wrap; padding: 8px 10px;
         border-radius: var(--r-ctl); background: var(--amber-soft); border: 1px solid color-mix(in srgb, var(--amber) 35%, var(--border));
         font-size: 12px; color: var(--text-2); }
.mvram b { color: var(--amber); }
.mvram .btn { margin-left: auto; }
.mh2 .lmk { margin-left: auto; font-size: 11px; color: var(--faint); }
/* #31c: the Model select must not shrink next to the Worker select */
.ctl2 .wsel { flex: 0 0 auto; }
.ctl2 .wsel .sel { min-width: 128px; }
/* phone: two selects both start with "Default ·", so keep the field labels visible */
@media (max-width: 700px) { .ctl2 .wsel .lab { display: inline-flex; min-width: 46px; } .ctl2 .wsel .sel { flex: 1; } }
@media (max-width: 1180px) { .mrow .mvram { order: 5; } .mrow .merr { order: 6; } }
@media (max-width: 700px) { .mvram .btn { margin-left: 0; width: 100%; } }
`;
  document.head.append(st);

  // ---------------------------------------------------------------- helpers
  const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const modelRow = (m, useTag, extra = "") => {
    const meta = META[m.key];
    const size = O.state === "downloading" && m.key === "large-v3" ? meta.size : (m.size_bytes || meta.size);
    const largeGone = ["missing", "downloading", "failed"].includes(O.state);
    const installed = m.key === "large-v3" ? !largeGone : m.installed === true;
    let status;
    if (O.state === "downloading" && m.key === "large-v3") {
      status = `<span class="mdl"><span class="mdt mono">41% · 1.3 / ${gb(size)} · 2 min left</span>
        <span class="pbar" role="progressbar" aria-label="Large-v3 download" aria-valuenow="41" aria-valuemin="0" aria-valuemax="100"><i style="width:41%"></i></span>
        <button type="button" class="btn sm">Cancel</button></span>`;
    } else if (installed) {
      status = `<span class="wsdot ok"><span class="dot"></span>installed</span><span class="tag">${useTag}</span>${m.loaded && O.state !== "missing" ? `<span class="mem"><span class="dot"></span>in VRAM</span>` : ""}`;
    } else {
      status = `<span class="wsdot ${O.state === "failed" ? "bad" : "off"}"><span class="dot"></span>not downloaded</span>
        <button type="button" class="btn sm">${O.state === "failed" ? "Retry download" : "Download"}</button>`;
    }
    return `<li class="mrow">
      <div class="mid"><code>${m.model_id || m.key}</code><span class="mnm">${meta.label}</span></div>
      <span class="msz">${gb(size)}</span>
      <span class="mspd">${meta.speed}</span>
      <span class="mst">${status}</span>
      ${extra}
    </li>`;
  };

  // ---------------------------------------------------------------- 31a: System → Models
  const modelsBox = document.querySelector(".models");
  if (O.a && modelsBox) {
    const lv3ok = O.state === "installed" || O.state === "vram";
    const radios = (legend, name, val) => `<fieldset class="mdef"><legend>${legend}</legend>
      <label class="radio"><input type="radio" name="${name}"${val === "turbo" ? " checked" : ""}><span>Turbo</span></label>
      <label class="radio${lv3ok ? "" : " off"}"><input type="radio" name="${name}"${val === "large-v3" ? " checked" : ""}${lv3ok ? "" : " disabled"}><span>Large-v3</span></label>
      ${lv3ok ? "" : `<span class="muted">download Large-v3 first</span>`}</fieldset>`;
    const errLine = O.state === "failed"
      ? `<span class="merr" role="alert">Download failed: connection reset at 1.9 / 3.1 GB</span>` : "";
    const vram = O.state === "vram"
      ? `<div class="mvram" role="alert"><span><b>Not enough VRAM to load Large-v3.</b> LM Studio is using 5.4 GB of the 8.6 GB. Quit it, then Retry.</span><button type="button" class="btn sm">Retry</button></div>` : "";
    modelsBox.innerHTML = `
      <div class="mh2"><span class="micro">Models</span>
        <span class="fold">Worker cache: <code>worker/cuda/models</code> → <code>/models</code></span>
        ${real ? "" : `<span class="lmk">${sample("SAMPLE")}</span>`}
      </div>
      <ul class="mlist">
        ${modelRow({ ...turbo, loaded: O.state === "installed" ? turbo.loaded : false }, liveModel === "turbo" ? "Live" : (finalModel === "turbo" ? "Final" : ""))}
        ${modelRow({ ...large, loaded: O.state === "installed" ? large.loaded : false }, liveModel === "large-v3" ? "Live" : (finalModel === "large-v3" ? "Final" : ""), errLine + vram)}
      </ul>
      ${radios("Final transcripts:", "lm-final", finalModel)}
      ${radios("Live:", "lm-live", liveModel)}
      <p class="mnote">Only one model stays in VRAM: the other one is unloaded first, so switching takes a few seconds.</p>`;
  }

  // ---------------------------------------------------------------- 31b: recorder → Live model hint
  if (O.b) {
    const row = document.querySelector(".orow:has(#opt-lmodel)");
    const hint = row && row.querySelector(".ohint");
    const installed = large.installed !== false && O.state !== "missing";
    let txt;
    if (!installed) txt = "Turbo: shortest delay · download Large-v3 (3.1 GB) in System → Models";
    else if (O.measured) txt = `Turbo <span class="mono">~${Math.round(O.measured.turbo)} s</span> behind · Large-v3 <span class="mono">~${Math.round(O.measured.large)} s</span> behind (measured)`;
    else txt = "Turbo: shortest delay · Large-v3: better text, more delay";
    if (hint) hint.innerHTML = txt;
  }

  // ---------------------------------------------------------------- 31c: Transcribe → Model select
  if (O.c) {
    const ctl = document.querySelector(".newcard .ctl2");
    const field = ctl && ctl.querySelector(".field");
    if (ctl && field && !ctl.querySelector(".wsel.lm31m")) {
      const installed = large.installed !== false && O.state !== "missing";
      const sel = el(`<label class="wsel lm31m"><span class="lab">Model</span>
        <select class="sel" aria-label="Model">
          <option value="">Default · ${META[finalModel].label}</option>
          <option value="turbo">Turbo (fast)</option>
          <option value="large-v3"${installed ? "" : " disabled"}>Large-v3 (more accurate)${installed ? "" : " · not downloaded"}</option>
        </select></label>`);
      ctl.insertBefore(sel, field);
    }
  }

  // ---------------------------------------------------------------- 31d: missing-model banner
  if (O.d && real === false) {
    const t = sample("SAMPLE");
    const main = document.querySelector("#p-transcribe");
    const banner = el(O.state === "downloading"
      ? `<div class="mbanner dl" role="status" aria-live="polite"><span class="mic2" aria-hidden="true">↓</span>
          <div class="mt"><b>Downloading Large-v3</b>
            <span class="mono">41% · 1.3 / 3.1 GB · 2 min left</span>
            <div class="pbar" role="progressbar" aria-label="Large-v3 download" aria-valuenow="41" aria-valuemin="0" aria-valuemax="100"><i style="width:41%"></i></div>
          </div>
          <button type="button" class="btn sm">Cancel</button></div>`
      : `<div class="mbanner" role="status"><span class="mic2" aria-hidden="true">!</span>
          <div class="mt">
            <b>${O.state === "failed" ? "Large-v3 download failed" : O.state === "cancelled" ? "Large-v3 download cancelled" : "Large-v3 isn't downloaded on this machine"}</b>
            <span>${O.state === "failed" ? "Connection reset at 1.9 / 3.1 GB. Turbo keeps working." : O.state === "cancelled" ? "Nothing was installed. Turbo keeps working." : "Turbo keeps working until it's here — 3.1 GB."}</span>
          </div>
          <span class="mbtns"><button type="button" class="btn sm primary">${O.state === "failed" ? "Retry download" : O.state === "cancelled" ? "Download Large-v3 again" : "Download Large-v3"}</button></span></div>`);
    banner.dataset.lm31 = "1";
    if (main) main.insertBefore(banner, main.firstChild);
    // inline SAMPLE chip (the rest of the page is real; only the download state is sample)
    const mt = banner.querySelector(".mt b");
    if (mt) mt.insertAdjacentHTML("beforeend", ` <span style="font:600 9.5px var(--mono);letter-spacing:.06em;color:var(--faint);margin-left:6px">SAMPLE</span>`);
  }

  // ---------------------------------------------------------------- 31d inline: System → Workers row
  if (O.d && O.inlineWorker) {
    const row = [...document.querySelectorAll(".wlist .wrow")][0];
    if (row) {
      const sub = el(`<div class="wsub" role="status"><span class="mt" style="flex-direction:row;gap:8px;align-items:center">
        <b style="font-size:12.5px">Large-v3 isn't downloaded on this machine</b>
        <span>Turbo keeps working · 3.1 GB</span></span>
        <button type="button" class="btn sm">Download Large-v3</button></div>`);
      row.after(sub);
    }
  }

  window.__LM_APPLIED = true;
})();
