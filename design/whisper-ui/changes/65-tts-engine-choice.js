/* #65 — Text-to-speech engine choice (DR-1). Design prototype only: injected into the live, BUILT Connections card
 * (web/src/components/WyomingForm.tsx / HomeAssistant.tsx are never edited). Static DOM edits for screenshots.
 *   window.P65.apply({ steps: "abce", lang: "en"|"ar", eng: "paradee"|"lfm3", state: "present"|"absent"|"downloading"|"unavailable",
 *                      worker: "gpu-laptop", voices: <GET /api/tts/models body> })
 * a  engine cards for English (Paradee default · LFM3-Audio) with the DR-1 trade-off; Arabic keeps the read-only line
 * b  voice cards filtered to the chosen engine AND the listener's language; "default" = that language's default
 * c  LFM3-Audio not downloaded / downloading: still selectable, "Download in Voices" (opens Voices, never downloads)
 * e  listener row: LFM3-Audio rows name the GPU worker ("voice: Female · GPU · gpu-laptop")
 * (d = the Speak EN (LFM3) preset needs no UI change: the built strip shows it from GET /api/wyoming.)
 */
(function () {
  const CSS = `
.ha .p65-eng .ha-eng{margin-bottom:8px}
.ha .p65-eng .ha-d.p65-amb{color:var(--amber);font-weight:600}
.ha .p65-eng .p65-hint{display:block;margin-top:6px;font-size:12px;color:var(--muted)}
`;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const short = (n) => { const t = n.includes("_") ? n.slice(n.indexOf("_") + 1) : n; return t.charAt(0).toUpperCase() + t.slice(1); };
  const accent = (v) => (v.label || v.description || "").replace(/\s+—\s+/, " · ");
  const UTMOS = { af_heart: "4.40", am_puck: "4.32", bm_fable: "4.18", bf_isabella: "4.06" };

  function css() {
    if (document.getElementById("p65-css")) return;
    const s = document.createElement("style"); s.id = "p65-css"; s.textContent = CSS; document.head.appendChild(s);
  }

  function engineBlock(o, form, steps) {
    const fl = form.querySelector(".tts-eng")?.closest(".fl");
    if (!fl) return;
    const W = o.worker || "gpu-laptop";
    const lfm = o.eng === "lfm3";
    const off = o.state === "unavailable";
    const btnHtml = form.querySelector(".tts-open")?.outerHTML || '<button type="button" class="btn sm ghost tts-open">Open Workers &amp; models</button>';
    const dot = (st) => st === "present" ? '<span class="wsdot ok"><span class="dot"></span>installed</span>'
      : st === "downloading" ? '<span class="wsdot warn"><span class="dot"></span>downloading · 41 %</span>'
      : st === "unavailable" ? '<span class="wsdot bad"><span class="dot"></span>not available here</span>'
      : '<span class="wsdot off"><span class="dot"></span>not downloaded</span>';
    const cMissing = steps.includes("c") && lfm && (o.state === "absent" || o.state === "downloading");
    const status = lfm
      ? `<div class="tts-eng"><span><b>LFM3-Audio</b> · on ${esc(W)}'s GPU</span>${dot(o.state)}${cMissing ? btnHtml.replace(/>Open Workers &amp; models</, ">Download in Voices<") : btnHtml}</div>`
      : `<div class="tts-eng"><span><b>Paradee</b> · this machine's CPU · 8.46 MB</span>${dot("present")}${btnHtml}</div>`;
    const hint = cMissing
      ? `<span class="p65-hint">${o.state === "downloading" ? "Downloading on " + esc(W) + ". You can save now; it speaks once the download finishes." : "Nothing downloads by itself. You can save now; it speaks once LFM3-Audio is downloaded."}</span>`
      : "";
    if (o.lang === "ar") {
      // Arabic has one engine: keep the built read-only line, only the subtitle names the worker.
      fl.querySelector(".tts-eng").outerHTML = status.replace("· on " + esc(W) + "'s GPU", "· Arabic · " + esc(W) + "'s GPU · about 3.3 GB");
      if (cMissing) fl.insertAdjacentHTML("beforeend", hint);
      fl.classList.add("p65-eng");
      return;
    }
    const lfmDesc = off ? "Runs on the Linux GPU worker — not available here"
      : cMissing ? null : `Uses about 3.3 GB of ${esc(W)}'s GPU, shared with Whisper`;
    fl.classList.add("p65-eng");
    fl.innerHTML = `<span id="p65-el">Engine</span>
      <div class="ha-eng" role="radiogroup" aria-labelledby="p65-el">
        <label class="${lfm ? "" : "on"}"><input type="radio" name="p65-eng" ${lfm ? "" : "checked"}><b>Paradee<span class="tag">default</span></b><span class="ha-d">About 15× faster · uses no GPU memory</span></label>
        <label class="${lfm && !off ? "on" : ""}${off ? " off" : ""}"><input type="radio" name="p65-eng" ${lfm && !off ? "checked" : ""} ${off ? "disabled" : ""}><b>LFM3-Audio</b>${lfmDesc ? `<span class="ha-d">${lfmDesc}</span>` : `<span class="ha-d">Uses about 3.3 GB of ${esc(W)}'s GPU, shared with Whisper</span><span class="ha-d p65-amb">${o.state === "downloading" ? "Downloading · 41 %" : "Not downloaded yet"}</span>`}</label>
      </div>${status}${hint}`;
  }

  function voicesBlock(o, form, steps) {
    const grid = form.querySelector(".tts-voices");
    if (!grid) return;
    const fl = grid.closest(".fl");
    const row = (o.voices?.models || []).find((m) => m.engine === o.eng);
    if (!row) return;
    const filter = steps.includes("b");
    let vs = row.voices.slice();
    if (filter) vs = vs.filter((v) => (v.languages || row.languages).includes(o.lang));
    const def = filter ? (vs.find((v) => v.default) || vs[0])?.name : vs.find((v) => v.default)?.name;
    // Selected: the preset/row voice if listed, else the default (built behaviour).
    const want = o.voice && vs.some((v) => v.name === o.voice) ? o.voice : def;
    const play = form.querySelector(".tts-play svg")?.outerHTML || "";
    const canPlay = o.eng === "paradee" || o.state === "present";
    const W = o.worker || "gpu-laptop";
    const playHint = `Download ${row.label} first to hear the voices (System → Machines &amp; models → Voices).`;
    grid.innerHTML = vs.map((v) => `<div class="tts-v${v.name === want ? " on" : ""}"><label><input type="radio" name="p65-v" ${v.name === want ? "checked" : ""}><b>${short(v.name)}${v.name === def ? '<span class="tag tts-def">default</span>' : ""}</b><span class="tts-acc">${esc(accent(v))}</span><span class="tts-mos"><code>${v.name}</code>${UTMOS[v.name] ? ` · <span>UTMOS ${UTMOS[v.name]}</span>` : ""}</span></label><div class="tts-pl"><button type="button" class="btn sm tts-play" ${canPlay ? "" : "disabled"} title="${canPlay ? "" : playHint}">${play}Play</button></div></div>`).join("");
    const lab = fl.querySelector(":scope > span");
    if (lab) lab.innerHTML = `Default voice <small>· Home Assistant can pick another of the ${vs.length}</small>`;
    const smp = fl.querySelector(".tts-sample");
    const sentence = (o.lang === "ar" ? o.voices?.sample?.ar : o.voices?.sample?.en) || "";
    if (smp) smp.innerHTML = canPlay ? `Plays: <q>${esc(sentence)}</q> · made on ${o.eng === "lfm3" ? esc(W) : "this machine"}, nothing is sent out.` : playHint;
  }

  function rows(o) {
    const W = o.worker || "gpu-laptop";
    document.querySelectorAll("table.ha-lt td[data-l='Engine']").forEach((td) => {
      if (!/^LFM3-Audio/.test(td.textContent)) return;
      const s = td.querySelector("small");
      if (s && !s.dataset.p65) { s.textContent = s.textContent.replace(/· GPU$/, `· GPU · ${W}`); s.dataset.p65 = "1"; }
    });
  }

  function apply(o) {
    css();
    const steps = o.steps || "";
    const form = document.querySelector("form.ha-form");
    if (form && o.view !== "row") {
      if (steps.includes("a")) engineBlock(o, form, steps);
      if (steps.includes("a") || steps.includes("b")) voicesBlock(o, form, steps);
    }
    if (steps.includes("e")) rows(o);
  }
  window.P65 = { apply };
})();
