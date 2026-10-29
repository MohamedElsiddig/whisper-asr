/**
 * #57 English fast engines (Parakeet v2 + LFM3-Audio) — PROPOSED, review only. Not imported by the app.
 * Injected on the real console by tools/p57-review.cjs: window.__S52 = { state }, sets window.__S52_APPLIED.
 * Reuses shipped classes only (.models .mrow .mid .mnm .msz .mspd .mst .wsdot .tag .ktag .mem .btn.sm .seg.sm
 * .mdef .radio .sel .wsel .mnote .mvram .merr .mreason .orow .ohint .jst). New CSS is scoped with the p57- prefix.
 * All Parakeet / LFM3 data is [sample]; transcript lines are masked as [sample].
 *
 * States
 *  57a  rows · rows-lx · rows-lx-gpu · rows-lx-cur (laptop rows as shipped, for the left side)
 *  57b  fb-ar (job: Parakeet → Large-v3) · fb-lms (job: LFM3 → Large-v3, LM Studio down)
 *  57c  opts-menu · opts-auto · opts-ar · opts-en
 *  57d  radios
 *  57e  cmp-en · cmp-ar
 *  57f  live-auto · live-en   (the review script turns Live on first)
 *  57g  dict · job-pk · opts-names
 *  57h  err-mac · err-lx · opts-missing
 *  57i  hist
 */
(function () {
  const S = window.__S52 || {};
  const st = S.state || "";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;

  const CSS = `
.p57-lic{display:block;font:11px var(--mono);color:var(--faint);margin-top:2px;font-feature-settings:normal}
.ktag.p57-en{margin-left:0;color:var(--text-2)}
.ktag.p57-lms{margin-left:0}
.mrow .p57-dev{grid-column:1/-1;display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap;font-size:12px;color:var(--muted);padding-top:2px}
.mrow .p57-dev b{color:var(--text);font-weight:600}
.mrow .p57-dev .seg.sm button{min-width:52px}
.p57-cmd{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--amber)}
.p57-cmd code{font:500 12px var(--mono);color:var(--text-2);background:var(--inset);border:1px solid var(--border);border-radius:var(--r-chip);padding:1px 6px;font-feature-settings:normal}
.p57-note{display:flex;align-items:flex-start;gap:8px;margin:10px 0 0;padding:8px 10px;border-radius:var(--r-ctl);background:var(--inset);border:1px solid var(--border);font-size:12px;color:var(--text-2);line-height:1.45}
.p57-note svg{width:14px;height:14px;flex:none;margin-top:1px;color:var(--primary)}
.p57-note b{font-weight:600;color:var(--text)}
.p57-note .p57-a{color:var(--primary);font-weight:600;text-decoration:none;white-space:nowrap}
.p57-note.p57-wide{margin:0 13px 10px}
.mdef .p57-fb{flex-basis:100%;display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:-2px 0 2px 134px;font-size:12px;color:var(--muted)}
.mdef .p57-fb .sel{height:28px}
.p57-pop{position:relative}
.p57-menu{position:absolute;z-index:40;top:calc(100% + 4px);left:0;min-width:100%;width:max-content;max-width:420px;background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--r-ctl);box-shadow:0 10px 28px rgba(15,23,42,.16);padding:4px;font-size:12.5px}
.p57-menu .p57-gl{padding:6px 9px 3px;font-size:10.5px;font-weight:600;letter-spacing:.05em;text-transform:uppercase;color:var(--faint)}
.p57-menu .p57-o{display:flex;align-items:baseline;gap:8px;padding:7px 9px;border-radius:var(--r-chip);color:var(--text);white-space:nowrap}
.p57-menu .p57-o small{font-size:11.5px;color:var(--muted)}
.p57-menu .p57-o.on{background:var(--primary-soft);color:var(--primary);font-weight:600}
.p57-menu .p57-o.off{color:var(--faint)}
.p57-menu .p57-o.off small{color:var(--faint)}
.p57-strip{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 13px 10px;padding:7px 10px;border-radius:var(--r-ctl);background:var(--inset);border:1px solid var(--border);font-size:12px;color:var(--text-2)}
.p57-strip svg{width:14px;height:14px;color:var(--primary);flex:none}
.p57-strip b{font-weight:600;color:var(--text)}
.p57-strip .p57-sep{color:var(--faint)}
.p57-cmpsel{align-self:flex-start;display:inline-flex;align-items:center;gap:8px;margin:0 0 10px;font-size:12.5px;font-weight:600}
.p57-cmpsel .sel{height:30px;min-width:220px}
.p57-hfb{display:block;font-size:11px;color:var(--faint)}
.p57-dnote{display:block;margin-top:4px;color:var(--muted)}
.field.p57-off{background:var(--inset)}
.field.p57-off input::placeholder{color:var(--muted)}
.p57-lh{display:block;font-size:11px;color:var(--faint);margin-top:2px}
@media (max-width: 760px){
  .mrow .mid:has(.ktag){flex-wrap:wrap;row-gap:4px}
  .mdef .p57-fb{margin-left:0}
  .mrow .p57-dev{order:4}
  .mrow .p57-dev .seg.sm{width:auto}
  .mrow .p57-dev .seg.sm button{height:36px}
  .p57-menu{max-width:calc(100vw - 40px);white-space:normal}
  .p57-menu .p57-o{white-space:normal;flex-wrap:wrap}
  .p57-cmpsel{display:flex;flex-direction:column;align-items:stretch}
  .p57-cmpsel .sel{height:40px;font-size:16px}
}`;
  if (!$("#p57-css")) {
    const s = document.createElement("style");
    s.id = "p57-css";
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  // ---------- privacy: transcript lines and home paths
  const maskAll = () => {
    $$(".segs p").forEach((p, i) => (p.textContent = `[sample] transcript line ${i + 1}`));
    const re = /\/Users\/[^/\s"']+/g;
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "/Users/<name>");
  };

  // ---------- model rows
  const row = ({ code, name, tags = "", size, spd, lic = "", st, extra = "" }) => `
    <li class="mrow">
      <div class="mid"><code>${code}</code><span class="mnm">${name}</span>${tags}</div>
      <span class="msz">${size}</span>
      <span class="mspd">${spd}${lic ? `<small class="p57-lic">${lic}</small>` : ""}</span>
      <span class="mst">${st}</span>${extra}
    </li>`;
  const dot = (c, t) => `<span class="wsdot ${c}"><span class="dot"></span>${t}</span>`;
  const tag = (t) => `<span class="tag">${t}</span>`;
  const b = (t, cls = "") => `<button type="button" class="btn sm ${cls}">${t}</button>`;
  const EN = `<span class="ktag p57-en" title="Transcribes English only; other languages use Whisper">English only</span>`;
  const LMS = `<span class="ktag p57-lms" title="Served by LM Studio, not by this worker">LM Studio</span>`;
  const PK_LIC = "NVIDIA Parakeet TDT 0.6B v2 · CC-BY-4.0";
  const LF_LIC = "LiquidAI LFM3-Audio-2B · LFM licence";

  const turbo = (lx, extra) => row({ code: "whisper-large-v3-turbo", name: "Turbo", size: "1.6 GB", spd: "fast · ~35–45× realtime", st: lx ? `${dot("ok", "installed")}${tag("Live")}${extra || ""}` : `${dot("ok", "installed")}${tag("Live")}` });
  const large = (lx, extra) => row({ code: "whisper-large-v3", name: "Large-v3", size: "3.1 GB", spd: "more accurate, slower · ~10–15×", st: lx ? `${dot("ok", "installed")}${tag("Final")}${extra || ""}` : `${dot("ok", "installed")}${tag("Final transcripts")}` });
  const pkMac = (stHtml, extra = "") => row({ code: "parakeet-tdt-0.6b-v2", name: "Parakeet v2", tags: EN, size: "2.5 GB", spd: "fastest · English recordings", lic: PK_LIC, st: stHtml, extra });
  const lfm = (size, stHtml, extra = "") => row({ code: "lfm3-audio-2b", name: "LFM3-Audio", tags: EN + LMS, size, spd: "fast · English · no timestamps", lic: LF_LIC, st: stHtml, extra });
  const devRow = (gpu) => `<div class="p57-dev"><b id="p57-dv">Runs on</b>
      <div class="seg sm" role="radiogroup" aria-labelledby="p57-dv"><button type="button" aria-pressed="${!gpu}">CPU</button><button type="button" aria-pressed="${gpu}">GPU</button></div>
      <span>${gpu ? "GPU · 2.5 GB files · about 3 GB VRAM — swaps with Large-v3 (one model in VRAM)" : "CPU · 0.7 GB files · no VRAM — the GPU stays free for Large-v3"}</span></div>`;

  function rows(mode) {
    const list = $(".models .mlist");
    if (!list) return;
    const fold = $(".models .mh2 .fold");
    const lx = mode.startsWith("lx") || mode.startsWith("err-lx");
    if (lx && fold) fold.innerHTML = `Worker cache: <code>worker/cuda/models</code> → <code>/models</code>`;
    const unl = b("Unload");
    const rm = b("Remove from disk", "ghost danger");
    let html = "";
    if (mode === "mac") {
      html = turbo() + large() + pkMac(b(`${ic("dl")}Download`)) + lfm("3.3 GB", `${dot("off", "not loaded")}<span class="mnote" style="margin:0">loads on first use</span>`);
    } else if (mode === "lx-cur") {
      html = turbo(true, `<span class="mem"><span class="dot"></span>in VRAM</span>${unl}`) + large(true, rm);
    } else if (mode === "lx" || mode === "lx-gpu") {
      const gpu = mode === "lx-gpu";
      html =
        turbo(true, `<span class="mem"><span class="dot"></span>in VRAM</span>${unl}`) +
        large(true, rm) +
        row({ code: "parakeet-tdt-0.6b-v2", name: "Parakeet v2", tags: EN, size: gpu ? "2.5 GB" : "0.7 GB", spd: "fastest · English recordings", lic: PK_LIC, st: `${dot("ok", "installed")}<span class="mem"><span class="dot"></span>${gpu ? "in VRAM" : "in RAM"}</span>${unl}`, extra: devRow(gpu) }) +
        lfm("3.3 GB", `${dot("ok", "loaded in LM Studio")}<span class="mem"><span class="dot"></span>20K context</span>${unl}`);
    } else if (mode === "err-mac") {
      html =
        turbo() + large() +
        pkMac(`<span class="p57-cmd">Needs the Parakeet add-on — run <code>make setup-parakeet</code></span>${b(`${ic("copy")}Copy command`)}`) +
        lfm("3.3 GB", `${dot("warn", "LM Studio not running")}`, `<span class="mreason">Start LM Studio (host.docker.internal:1234) to use LFM3-Audio. Jobs that ask for it use Large-v3 meanwhile.</span>`);
    } else if (mode === "err-lx") {
      html =
        turbo(true, `<span class="mem"><span class="dot"></span>in VRAM</span>${unl}`) + large(true, rm) +
        row({ code: "parakeet-tdt-0.6b-v2", name: "Parakeet v2", tags: EN, size: "2.5 GB", spd: "fastest · English recordings", lic: PK_LIC, st: `${dot("ok", "installed")}`, extra: devRow(true) + `<div class="mvram" role="alert"><span><b>Not enough VRAM to load Parakeet v2 on the GPU.</b> It needs about 3 GB; 1.2 GB is free on gpu-laptop.</span>${b("Run it on the CPU")}</div>` }) +
        lfm("3.3 GB", `${dot("off", "not loaded")}${b("Load")}`, `<span class="mreason">Loads with a 20K context (about 3.3 GB VRAM) and unloads after 10 min idle — unless you loaded it yourself.</span>`);
    }
    list.innerHTML = html;
    const note = $$(".models > .mnote");
    if (mode === "mac" || mode === "err-mac") {
      if (note[0]) note[0].textContent = "Managed by LM Studio — remove it there. LFM3-Audio is listed because LM Studio has it.";
    } else {
      // laptop: the Mac's LM Studio line does not exist there; the last note is the VRAM line
      if (note.length > 1) note[0].remove();
      const last = $$(".models > .mnote").pop();
      if (last) last.textContent = mode === "lx-cur" ? "Only one model stays in VRAM: the other one is unloaded first, so switching takes a few seconds." : "Only one Whisper model stays in VRAM. Parakeet v2 on the CPU needs none; LFM3-Audio's memory is held by LM Studio.";
    }
    if (mode === "err-lx") {
      const n = document.createElement("p");
      n.className = "mnote";
      n.innerHTML = "Not on gpu-laptop? A worker that doesn't list Parakeet v2 shows <b>Not available on gpu-laptop — update the worker</b> instead of Download.";
      $(".models").appendChild(n);
    }
  }

  function radios() {
    const fs = $$(".models fieldset.mdef");
    const add = (f, label, checked) => {
      const l = document.createElement("label");
      l.className = "radio";
      l.innerHTML = `<input type="radio" name="${f.querySelector("input").name}" ${checked ? "checked" : ""}><span>${label}</span>`;
      f.appendChild(l);
      return l;
    };
    if (fs[0]) {
      fs[0].querySelectorAll("input").forEach((i) => (i.checked = false));
      const pk = add(fs[0], "Parakeet v2 <span class=\"muted\">(English)</span>", true).querySelector("input");
      const force = () => { fs[0].querySelectorAll("input").forEach((i) => (i.checked = i === pk)); };
      force(); setTimeout(force, 0); setTimeout(force, 200);
      const fb = document.createElement("span");
      fb.className = "p57-fb";
      fb.innerHTML = `Other languages use <select class="sel" aria-label="Model for other languages"><option>Large-v3</option><option>Turbo</option></select><span>· Auto picks Parakeet only when it's clearly English</span>`;
      fs[0].appendChild(fb);
    }
    if (fs[1]) {
      fs[1].querySelectorAll("input").forEach((i, k) => (i.checked = k === 0));
      add(fs[1], "Parakeet v2 <span class=\"muted\">(English)</span>", false);
    }
    const last = $$(".models > .mnote").pop();
    if (last) last.textContent = "Parakeet v2 is English only: Arabic, and anything Auto doesn't hear as English, uses the model you pick here. Live uses Parakeet only when you set the language to English.";
  }

  // ---------- Transcribe options
  const modelSel = (root = document) => $$(".wsel", root).find((l) => /Model/.test(l.querySelector(".lab")?.textContent || ""))?.querySelector("select");
  const OPTS = [
    ["", "Default · Large-v3"],
    ["turbo", "Turbo (fast)"],
    ["large-v3", "Large-v3 (more accurate)"],
    ["parakeet-v2", "Parakeet v2 (English only)"],
    ["lfm3-audio", "LFM3-Audio (English only)"],
  ];
  function setLang(root, v) {
    const g = $$(".seg[aria-labelledby=lang-lab] button", root);
    g.forEach((x) => x.setAttribute("aria-pressed", String(x.textContent.trim() === v)));
  }
  function summary(text) {
    const els = $$(".newcard *").filter((e) => e.children.length <= 3 && /Mic only · Live/.test(e.textContent) && e.textContent.length < 200);
    const el = els[els.length - 1];
    if (el) el.innerHTML = text;
  }
  function opts(mode) {
    const root = $("#nt-opts") || document;
    const live = modelSel(root);
    if (!live) return;
    // a detached copy: the React-controlled select would snap back to its own value on the next render
    const sel = live.cloneNode(false);
    live.replaceWith(sel);
    sel.innerHTML = OPTS.map(([v, t]) => `<option value="${v}">${t}</option>`).join("");
    const ctl = $(".ctl2.optctl", root);
    const note = (html) => {
      const p = document.createElement("p");
      p.className = "p57-note";
      p.setAttribute("role", "note");
      p.innerHTML = `${ic("alert")}<span>${html}</span>`;
      ctl.insertAdjacentElement("afterend", p);
    };
    if (mode === "menu" || mode === "missing") {
      sel.value = "";
      const wrap = sel.closest(".wsel");
      wrap.classList.add("p57-pop");
      const o = (t, s, cls = "") => `<div class="p57-o ${cls}">${t}${s ? `<small>${s}</small>` : ""}</div>`;
      const m = document.createElement("div");
      m.className = "p57-menu";
      m.setAttribute("role", "listbox");
      m.innerHTML =
        o("Default · Large-v3", "", "on") +
        `<div class="p57-gl">Any language</div>` + o("Turbo", "fast") + o("Large-v3", "more accurate") +
        `<div class="p57-gl">English only</div>` +
        (mode === "missing"
          ? o("Parakeet v2", "not downloaded · System → Workers &amp; models", "off") + o("LFM3-Audio", "LM Studio isn't running", "off")
          : o("Parakeet v2", "fastest · other languages use Large-v3") + o("LFM3-Audio", "LM Studio · no timestamps"));
      wrap.appendChild(m);
      return;
    }
    sel.value = "parakeet-v2";
    if (mode === "auto") {
      setLang(root, "Auto");
      note(`<b>Auto:</b> English → Parakeet v2 · anything else → Large-v3. <a class="p57-a" href="#/system?tab=workers">Change</a>`);
      summary("<b>Auto</b> · Default · This Mac · Parakeet v2, else Large-v3 · No names · Mic only · Live off");
    } else if (mode === "ar") {
      setLang(root, "Arabic");
      note(`<b>Arabic uses Large-v3</b> — Parakeet v2 is English only.`);
      summary("<b>Arabic</b> · Default · This Mac · Large-v3 · No names · Mic only · Live off");
    } else if (mode === "en" || mode === "names") {
      setLang(root, "English");
      summary("<b>English</b> · Default · This Mac · Parakeet v2 · No names · Mic only · Live off");
      if (mode === "names") {
        const f = $(".field", ctl);
        if (f) {
          f.classList.add("p57-off");
          const i = f.querySelector("input");
          i.placeholder = "Names & terms — Parakeet v2 doesn't use them";
          i.readOnly = true;
          i.setAttribute("aria-describedby", "p57-nn");
          f.title = "Parakeet v2 can't take a word list. Pick a Whisper model to use names and terms.";
        }
        note(`<span id="p57-nn"><b>Dictionary not used</b> — Parakeet v2 can't take a word list. Pick a Whisper model if names matter.</span>`);
      }
    }
  }

  // ---------- Live
  function live(mode) {
    const root = $("#nt-opts") || document;
    const seg = $(".seg[aria-labelledby=opt-lmodel]", root);
    if (!seg) return;
    const bt = document.createElement("button");
    bt.type = "button";
    bt.textContent = "Parakeet v2";
    const hint = seg.closest(".orow")?.querySelector(".ohint");
    if (mode === "auto") {
      setLang(root, "Auto");
      bt.disabled = true;
      bt.title = "Set the language to English to use Parakeet live";
      bt.setAttribute("aria-describedby", "p57-lh");
      if (hint) hint.innerHTML = `Turbo: shortest delay · Large-v3: better text, more delay<span class="p57-lh" id="p57-lh">Parakeet v2: set the language to English to use it live</span>`;
    } else {
      setLang(root, "English");
      const old = $$("button", seg);
      old.forEach((x) => x.setAttribute("aria-pressed", "false"));
      bt.setAttribute("aria-pressed", "true");
      if (hint) hint.innerHTML = `Parakeet v2: English only, shortest delay<span class="p57-lh">Switching the language back to Auto or Arabic puts Live on Turbo</span>`;
    }
    seg.appendChild(bt);
  }

  // ---------- job page
  function jobStrip(html) {
    const ch = $("section.card.job .ch.jh");
    if (!ch) return;
    const d = document.createElement("div");
    d.className = "p57-strip";
    d.setAttribute("role", "note");
    d.innerHTML = `${ic("alert")}${html}`;
    // the strip sits between the header and the tabs: it explains the model shown in the meta line
    const tabs = $("section.card.job .jtabs");
    (tabs || ch).insertAdjacentElement(tabs ? "beforebegin" : "afterend", d);
  }
  function setMetaModel(m) {
    const sm = $("section.card.job .fname small");
    if (!sm) return;
    const w = document.createTreeWalker(sm, NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) n.nodeValue = n.nodeValue.replace(/large-v3(-turbo)?|turbo/, m);
  }

  // ---------- compare
  function compare(mode) {
    const cs = $(".cstart");
    if (!cs) return;
    const ar = mode === "ar";
    const pick = ar ? "Turbo" : "Parakeet v2";
    const p = cs.querySelector("p");
    const btn = cs.querySelector(".btn.primary");
    const wrap = document.createElement("div");
    wrap.className = "p57-cmpsel";
    const o = (t, s, cls = "") => `<div class="p57-o ${cls}">${t}${s ? `<small>${s}</small>` : ""}</div>`;
    wrap.innerHTML = `<label for="p57-b">Compare with</label><span class="p57-pop" style="display:inline-block"><select id="p57-b" class="sel"><option>${pick}</option></select>
      <div class="p57-menu" role="listbox">${
        ar
          ? o("Turbo", "fast", "on") + o("Parakeet v2", "English only — this recording is Arabic", "off") + o("LFM3-Audio", "English only — this recording is Arabic", "off")
          : o("Turbo", "fast") + o("Parakeet v2", "fastest · English only", "on") + o("LFM3-Audio", "no timestamps — can't be lined up by time", "off")
      }</div></span>`;
    cs.insertBefore(wrap, cs.firstChild);
    if (p) p.innerHTML = ar
      ? `Transcribe this recording again with <b>Turbo</b> (fast · ~35–45× realtime) and compare it with your Large-v3 transcript line by line. Nothing leaves this machine.`
      : `Transcribe this recording again with <b>Parakeet v2</b> (fastest · English only) and compare it with your Large-v3 transcript line by line. Nothing leaves this machine.`;
    if (btn) btn.lastChild.nodeValue = `Run ${pick}`;
    const note = $(".cmp .paneltools .note, .paneltools .note");
    if (note) note.textContent = note.textContent.replace("two models", "pick the second model");
  }

  // ---------- dictionary
  function dict() {
    const card = $$(".stpanel:not([hidden]) .card")[0];
    if (!card) return;
    const foot = $$("*", card).filter((e) => /Sent with every final transcript/.test(e.textContent) && e.children.length < 3).pop();
    if (foot) {
      const s = document.createElement("span");
      s.className = "p57-dnote";
      s.textContent = "Whisper models use these words, and LFM3-Audio gets them as spelling hints. Parakeet v2 can't take a word list.";
      foot.appendChild(s);
    }
  }

  // ---------- history
  function hist() {
    const trs = $$("main table tbody tr");
    const set = (i, html) => {
      const td = trs[i]?.children[4];
      if (td) td.innerHTML = html;
    };
    set(0, `Large-v3<span class="p57-hfb" title="Asked for Parakeet v2 · Arabic detected">fallback from Parakeet v2</span>`);
    set(1, "Parakeet v2");
    set(4, "LFM3-Audio");
    const sel = $$("main select.sel").find((s) => s.getAttribute("aria-label") === "Model");
    if (sel) {
      const w = document.createElement("span");
      w.className = "p57-pop";
      w.style.display = "inline-block";
      sel.parentNode.insertBefore(w, sel);
      w.appendChild(sel);
      const o = (t, s, cls = "") => `<div class="p57-o ${cls}">${t}${s ? `<small>${s}</small>` : ""}</div>`;
      const m = document.createElement("div");
      m.className = "p57-menu";
      m.innerHTML = o("Any model", "", "on") + o("Turbo") + o("Large-v3") + o("Parakeet v2", "English only") + o("LFM3-Audio", "English only") + `<div class="p57-gl">Routing</div>` + o("Fell back to Whisper", "asked for an English-only model");
      w.appendChild(m);
    }
  }

  // ---------- dispatch
  maskAll();
  const map = {
    rows: () => rows("mac"),
    "rows-lx": () => rows("lx"),
    "rows-lx-gpu": () => rows("lx-gpu"),
    "rows-lx-cur": () => rows("lx-cur"),
    "err-mac": () => rows("err-mac"),
    "err-lx": () => rows("err-lx"),
    radios: () => { rows("mac"); radios(); },
    "radios-cur": () => rows("mac"),
    "opts-menu": () => opts("menu"),
    "opts-missing": () => opts("missing"),
    "opts-auto": () => opts("auto"),
    "opts-ar": () => opts("ar"),
    "opts-en": () => opts("en"),
    "opts-names": () => opts("names"),
    "live-auto": () => live("auto"),
    "live-en": () => live("en"),
    "fb-ar": () => jobStrip(`<span><b>Asked for Parakeet v2</b> <span class="p57-sep">·</span> Arabic detected <span class="p57-sep">·</span> transcribed with Large-v3</span>`),
    "fb-lms": () => jobStrip(`<span><b>Asked for LFM3-Audio</b> <span class="p57-sep">·</span> LM Studio wasn't running <span class="p57-sep">·</span> transcribed with Large-v3</span>`),
    "job-pk": () => { setMetaModel("parakeet-v2"); jobStrip(`<span><b>Dictionary not used</b> — Parakeet v2 can't take a word list.</span>`); },
    "job-pk-cur": () => setMetaModel("parakeet-v2"),
    "cmp-en": () => compare("en"),
    "cmp-ar": () => compare("ar"),
    dict,
    hist,
  };
  try { (map[st] || (() => {}))(); } catch (e) { console.log("p57 inject error", st, e && e.message); }
  $$(".p57-menu").forEach((m) => { const r = m.getBoundingClientRect(); const over = r.right - (document.documentElement.clientWidth - 8); if (over > 0) m.style.left = `${-over}px`; });
  maskAll();
  window.__S52_APPLIED = true;
})();
