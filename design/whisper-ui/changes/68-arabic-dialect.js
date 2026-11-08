/* #68 — Arabic dialect Whisper model ("Whisper Turbo · Arabic dialects", worker id large-v3-turbo-ar). Design prototype
 * only: static DOM edits injected into the live, BUILT pages for screenshots (web/src is never edited). Every download
 * figure, error, listener address and Last request is [sample].
 *   window.__S52 = { state: "<id>" }  then load this file; it sets window.__S52_APPLIED = true.
 * System → Models (68a)
 *   a-absent    row: not downloaded · Download · "3.2 GB download · 1.6 GB on disk"
 *   a-states    every other state stacked, each labelled: downloading · converting · ready · in VRAM ·
 *               download failed · conversion failed · checksum mismatch
 * Home Assistant listener (68b) — needs the Edit form open where marked
 *   b-form      [form, Assist AR] fourth engine card picked, Large-v3 card reworded, Dictionary off with the reason
 *   b-form-en   [form, Assist EN] the fourth card disabled: "Arabic only"
 *   b-form-dl   [form, Assist AR] card picked but not downloaded: Large-v3 answers until it is + Download in Models
 *   b-note-A    [table] Assist AR row on the new engine + one-time note "Assist AR now uses …" · Got it   (recommended)
 *   b-note-B    [table] no note: the engine cell says "switched from Large-v3 on 7 Nov"
 *   b-miss-A    [table] not downloaded: switched now, Large-v3 answers until it is · Download 3.2 GB   (recommended)
 *   b-miss-B    [table] not downloaded: stays on Large-v3, switches by itself once it is downloaded · Download
 * Last requests (68c) — needs Details open on Assist AR
 *   c-hint      "Home Assistant asked for English · answered in Arabic" under the result
 */
(function () {
  const o = window.__S52 || {};
  const st = o.state || "cur";
  const NAME = "Whisper Turbo · Arabic dialects";
  const SHORT = "Turbo · Arabic dialects";
  const DL = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M7 10.5l5 5 5-5M5 19.5h14"/></svg>';
  const INFO = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>';
  const WARN = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>';
  const CSS = `
.ktag.p68-ar{font-weight:500}
.mrow.p68-row .mid{flex-wrap:wrap;row-gap:3px}
.mrow.p68-row .mid code{flex-basis:100%;overflow:visible}
.mrow.p68-row .mnm{white-space:nowrap}
.mrow.p68-row > .merr{order:7}
.p68-step{display:inline-flex;align-items:center;height:20px;padding:0 7px;border-radius:var(--r-chip);background:var(--primary-soft);border:1px solid var(--primary-soft-border);color:var(--primary);font-size:11px;font-weight:600;white-space:nowrap}
.pbar.p68-ind i{width:100%!important;background:repeating-linear-gradient(-45deg,var(--primary) 0 8px,color-mix(in srgb,var(--primary) 55%,transparent) 8px 16px)}
.mrow > .p68-line{order:7;grid-column:1/-1;font-size:12px;color:var(--muted);line-height:1.45}
.mrow > .p68-line b{color:var(--text-2);font-weight:600}
.mrow > .p68-bad{order:7;grid-column:1/-1;display:flex;align-items:flex-start;gap:8px;padding:8px 10px;border-radius:var(--r-ctl);background:var(--red-soft);font-size:12px;color:var(--text-2);line-height:1.45}
.mrow > .p68-bad b{color:var(--red)}
.mrow > .p68-bad svg{width:14px;height:14px;flex:none;color:var(--red);margin-top:1px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.p68-cap{list-style:none;margin:12px 0 4px;font:600 11px var(--sans);letter-spacing:.04em;text-transform:uppercase;color:var(--faint)}
.p68-cap:first-child{margin-top:0}
.ha .ha-why.p68-info{background:var(--primary-soft);border:1px solid var(--primary-soft-border)}
.ha .ha-why.p68-info>svg{color:var(--primary)}
.ha .ha-why svg.i{fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ha .p68-was{display:block;font-size:11.5px;color:var(--muted);font-family:var(--sans);margin-top:2px}
.ha .p68-amb{color:var(--amber)!important}
.ha .p68-hint{display:flex;align-items:flex-start;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--text-2);margin-top:6px}
.ha .p68-hint .btn{margin-left:auto}
.ha .p68-ask{display:block;white-space:normal;font-size:11.5px;color:var(--muted);font-weight:400;margin-top:2px}
.ha label.chk.p68-off{cursor:not-allowed}
.ha label.chk.p68-off > span{color:var(--faint)}
.ha label.chk.p68-off small{color:var(--muted)}
`;
  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.appendChild(style);
  const done = () => { window.__S52_APPLIED = true; };

  // ------------------------------------------------------------------ 68a · System → Models row
  const status = {
    absent: `<span class="wsdot off"><span class="dot"></span>not downloaded</span><button type="button" class="btn sm">${DL}Download</button>`,
    dl: `<span class="mdl" role="status" aria-live="polite"><span class="mdt mono">1 of 2 · 41% · 1.3 / 3.2 GB · 2 min left</span><span class="pbar" role="progressbar" aria-label="${SHORT} download" aria-valuenow="41" aria-valuemin="0" aria-valuemax="100"><i style="width:41%"></i></span><button type="button" class="btn sm">Cancel</button></span>`,
    conv: `<span class="mdl" role="status" aria-live="polite"><span class="mdt">2 of 2 · converting · about a minute · 0:24</span><span class="pbar p68-ind" role="progressbar" aria-label="${SHORT} conversion" aria-valuetext="converting, about a minute"><i></i></span><button type="button" class="btn sm">Cancel</button></span>`,
    ready: `<span class="wsdot ok"><span class="dot"></span>installed</span><span class="tag">Assist AR</span><button type="button" class="btn sm ghost danger" aria-label="Remove from disk — ${SHORT}" title="Frees 1.6 GB">Remove from disk</button>`,
    loaded: `<span class="wsdot ok"><span class="dot"></span>installed</span><span class="tag">Assist AR</span><span class="mem"><span class="dot"></span>in VRAM</span><button type="button" class="btn sm" aria-label="Unload ${SHORT}" title="Unload ${SHORT} — the files stay on disk">Unload</button>`,
    fail: `<span class="wsdot bad"><span class="dot"></span>not downloaded</span><button type="button" class="btn sm">${DL}Retry download</button>`,
    convfail: `<span class="wsdot bad"><span class="dot"></span>not converted</span><button type="button" class="btn sm">Retry conversion</button>`,
    sha: `<span class="wsdot bad"><span class="dot"></span>checksum mismatch</span><button type="button" class="btn sm">${DL}Retry download</button>`,
  };
  const extra = {
    absent: "",
    dl: `<span class="p68-line">Step 2 converts it on this machine's processor (about a minute). Transcription keeps working meanwhile.</span>`,
    conv: `<span class="p68-line">Converting on the processor, no graphics memory. The 3.2 GB original is deleted once the 1.6 GB copy is ready. Cancel keeps the download, so converting again takes only the minute.</span>`,
    ready: "",
    loaded: "",
    fail: `<span class="merr" role="alert">Download failed: connection reset by huggingface.co after 1.3 GB [sample].</span>`,
    convfail: `<div class="p68-bad" role="alert">${WARN}<span><b>Conversion failed.</b> The converter stopped: out of memory at 11.8 GB [sample]. The 3.2 GB download is kept, so Retry only converts (about a minute).</span></div>`,
    sha: `<div class="p68-bad" role="alert">${WARN}<span><b>The download doesn't match the pinned file,</b> so it was deleted and nothing was installed. Retry downloads it again; if it happens twice, the file changed upstream — nothing will be used until the app is updated.</span></div>`,
  };
  const row = (k) => `<li class="mrow p68-row" data-p68="${k}">
    <div class="mid"><code>whisper-large-v3-turbo-ar</code><span class="mnm">${SHORT}</span><span class="ktag p68-ar" title="Transcribes Arabic only">Arabic only</span></div>
    <span class="msz">1.6 GB</span>
    <span class="mspd">spoken dialects · ~25× realtime<small class="p57-lic">3.2 GB download · 1.6 GB on disk</small></span>
    <span class="mst">${status[k]}</span>
    <div class="p57-dev"><b>About</b><span>Turbo fine-tuned on 13 Arabic dialects incl. Sudanese · no word list · oddadmix · Apache-2.0</span></div>
    ${extra[k]}
  </li>`;
  const caps = { dl: "Downloading [sample]", conv: "Converting — new [sample]", ready: "Ready · not loaded", loaded: "Ready · in VRAM", fail: "Download failed [sample error]", convfail: "Conversion failed [sample error]", sha: "Checksum mismatch [sample]" };

  function models(keys, captions) {
    const ul = document.querySelector(".models ul.mlist");
    if (!ul) return done();
    if (captions) {
      // the states sheet: only the new row's states, each with a caption
      ul.innerHTML = keys.map((k) => `<li class="p68-cap">${caps[k]}</li>${row(k)}`).join("");
    } else {
      // after Large-v3, before Parakeet: the Whisper rows stay together
      const rows = ul.querySelectorAll(":scope > li.mrow");
      const at = rows[2] || null;
      const t = document.createElement("template");
      t.innerHTML = row(keys[0]);
      ul.insertBefore(t.content.firstElementChild, at);
    }
    const notes = [...document.querySelectorAll(".models > p.mnote")];
    const vram = notes[0];
    if (vram) {
      const p = document.createElement("p");
      p.className = "mnote";
      p.textContent = `${SHORT} answers Home Assistant's Arabic listeners only for now — it isn't offered for Final or Live yet.`;
      vram.after(p);
    }
  }

  // ------------------------------------------------------------------ 68b · listener form
  function form({ lang, missing }) {
    const f = document.querySelector(".ha-form");
    if (!f) return done();
    const eng = f.querySelector(".ha-eng");
    const labels = [...eng.querySelectorAll(":scope > label")];
    const nm = labels[0]?.querySelector("input")?.name || "eng";
    const ar = lang === "ar";
    const l = document.createElement("label");
    l.className = ar ? "on" : "off";
    const d = !ar
      ? "Arabic only: set the language to Arabic"
      : missing
        ? "not downloaded · Large-v3 answers until it is"
        : "spoken dialects incl. Sudanese · GPU · no word list";
    l.innerHTML = `<input type="radio" name="${nm}" ${ar ? "checked" : "disabled"}><b>${NAME}<span class="tag ha-en">Arabic only</span></b><span class="ha-d${missing ? " amb" : ""}">${d}</span>`;
    eng.appendChild(l);
    // Large-v3 no longer claims "best for Arabic"
    const lg = labels[2];
    if (lg) lg.querySelector(".ha-d").textContent = "most accurate · any language · GPU";
    if (ar) {
      labels.forEach((x) => { x.classList.remove("on"); const i = x.querySelector("input"); if (i) i.checked = false; });
      l.querySelector("input").checked = true;
      const wide = eng.closest(".fl");
      if (missing) {
        const h = document.createElement("div");
        h.className = "p68-hint";
        h.setAttribute("role", "note");
        h.innerHTML = `<span>Nothing downloads by itself. You can save now; Large-v3 answers until ${SHORT} is downloaded (3.2 GB, then about a minute to convert).</span><button type="button" class="btn sm ghost">Download in Models</button>`;
        wide.appendChild(h);
      }
      const runs = [...f.querySelectorAll("label.fl")].find((x) => /Runs on/.test(x.textContent));
      const fh = runs?.querySelector(".fh");
      if (fh) fh.textContent = missing ? "Large-v3 answers here until the download finishes." : `${SHORT} swaps in on the worker's GPU the first time (a few seconds).`;
      // Dictionary: off for this model (owner, 7 Nov) — the box is shown, disabled, with the reason
      const voc = [...f.querySelectorAll("label.chk")].find((x) => /Dictionary/.test(x.textContent));
      if (voc) {
        voc.classList.add("p68-off");
        const i = voc.querySelector("input");
        i.disabled = true;
        i.checked = !!missing;
        voc.querySelector("small").textContent = missing
          ? `Only while Large-v3 answers. ${SHORT} doesn't take a word list.`
          : `Off: ${SHORT} doesn't take a word list. Your setting is kept for the other engines.`;
      }
    }
  }

  // ------------------------------------------------------------------ 68b · listener table (Assist AR row)
  function arRow() {
    return [...document.querySelectorAll("#ha-card tr.ha-main")].find((tr) => tr.querySelector(".ha-nm b")?.textContent.trim() === "Assist AR" && !tr.classList.contains("tts-tts"));
  }
  function table(kind) {
    const tr = arRow();
    if (!tr) return done();
    const td = tr.querySelector('td[data-l="Engine"]');
    const worker = td.querySelector("small")?.textContent || "GPU worker (this machine)";
    const sub = (html) => {
      const s = document.createElement("tr");
      s.className = "ha-sub";
      s.innerHTML = `<td colspan="9"><div style="display:flex;flex-direction:column;gap:8px">${html}</div></td>`;
      tr.classList.add("ha-hasSub");
      tr.after(s);
    };
    if (kind === "note-A") {
      td.innerHTML = `${NAME}<small>${worker}</small>`;
      sub(`<div class="ha-why p68-info" role="status">${INFO}<span><b>Assist AR now uses ${NAME}.</b> It keeps the dialect words Large-v3 turned into formal Arabic. To go back, Edit → Whisper Large-v3.</span><span class="sp"></span><button type="button" class="btn sm">Got it</button></div>`);
    }
    if (kind === "plain") td.innerHTML = `${NAME}<small>${worker}</small>`;
    if (kind === "note-B") {
      td.innerHTML = `${NAME}<small>${worker}</small><span class="p68-was">switched from Large-v3 on 7 Nov</span>`;
    }
    if (kind === "miss-A") {
      td.innerHTML = `${NAME}<small>${worker}</small><span class="p68-was p68-amb">Large-v3 answers until it's downloaded</span>`;
      sub(`<div class="ha-why amber" role="status">${WARN}<span><b>${NAME} isn't downloaded yet,</b> so Large-v3 answers Assist AR. 3.2 GB download, 1.6 GB on disk.</span><span class="sp"></span><button type="button" class="btn sm">${DL}Download</button></div>`);
    }
    if (kind === "miss-B") {
      td.innerHTML = `Whisper Large-v3<small>${worker}</small><span class="p68-was">→ ${SHORT} once it's downloaded</span>`;
      sub(`<div class="ha-why p68-info" role="status">${INFO}<span><b>Assist AR switches to ${NAME} by itself</b> once it's downloaded. Until then Large-v3 answers. 3.2 GB download, 1.6 GB on disk.</span><span class="sp"></span><button type="button" class="btn sm">${DL}Download</button></div>`);
    }
  }

  // ------------------------------------------------------------------ 68c · Last requests hint
  function recent() {
    const tables = [...document.querySelectorAll("#ha-card table.ha-rq")];
    const t = tables.find((x) => /ولّع|الحرارة/.test(x.textContent)) || tables[tables.length - 1];
    if (!t) return done();
    const rows = [...t.querySelectorAll("tr")].filter((r) => r.querySelector("td"));
    rows.forEach((r) => { const c = r.children[3]; if (c) c.textContent = SHORT; });
    const first = rows[0];
    if (first) {
      const res = first.children[5];
      const s = document.createElement("span");
      s.className = "p68-ask";
      s.textContent = "Home Assistant asked for English · answered in Arabic";
      res.appendChild(s);
    }
  }

  if (st === "a-absent") models(["absent"]);
  else if (st === "a-states") models(["dl", "conv", "ready", "loaded", "fail", "convfail", "sha"], true);
  else if (st === "b-form") form({ lang: "ar" });
  else if (st === "b-form-en") form({ lang: "en" });
  else if (st === "b-form-dl") form({ lang: "ar", missing: true });
  else if (st.startsWith("b-")) table(st.slice(2));
  else if (st === "c-hint") { table("plain"); recent(); }
  done();
})();
