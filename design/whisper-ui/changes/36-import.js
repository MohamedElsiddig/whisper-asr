/**
 * #36 Transcribe from a link (P3.8 · S4) — injected prototype for the REAL console.
 *
 *   window.__S = {
 *     entry:    "btn" | "link" | null,   // "From a link" as a 3rd button (A) or a text link under the actions (B)
 *     dialog:   null | "empty" | "resolving" | "preview" | "preview-direct"
 *               | "invalid" | "err-unsupported" | "err-removed" | "err-signin" | "err-bot"
 *               | "err-long" | "err-large" | "err-noaudio" | "err-network",
 *     job:      null | "fetching" | "queued" | "cancelled",   // the job card after Transcribe
 *     hist:     false | true,            // History row in the fetching state
 *     settings: false | true,            // System → Storage & access → Settings row
 *     off:      false | true,            // link import disabled in Settings
 *     hintOff:  false | true,            // disabled variant that keeps the button + a hint
 *   }
 *
 * Nothing is written to the app: no API call, no job, no settings saved. The dialog is a
 * body-level overlay; the entry button, the job card, the History row and the Settings row are
 * injected next to the real ones and re-applied on a 600 ms tick, because React re-renders them.
 * All titles, sizes and errors are SAMPLE DATA (no real link was fetched).
 */
(() => {
  const S = Object.assign(
    { entry: "btn", dialog: null, job: null, hist: false, settings: false, off: false, hintOff: false },
    window.__S || {},
  );
  const LINK = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.5.5l2-2a5 5 0 0 0-7-7l-1.2 1.2"/><path d="M14 11a5 5 0 0 0-7.5-.5l-2 2a5 5 0 0 0 7 7l1.2-1.2"/></svg>`;
  const X = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>`;
  const NOTE = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/></svg>`;
  const ALERT = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>`;

  /* ---------------------------------------------------------------- CSS */
  const CSS = `
/* ===== change 36: transcribe from a link (proposed) ===== */
/* -- entry ------------------------------------------------------------ */
.acts-r .li-open { gap: 7px; }
.acts-r .li-open svg.i { width: 14px; height: 14px; color: var(--muted); }
.acts-r .li-open:hover:not(:disabled) svg.i { color: var(--text); }
.li-offhint { margin: 8px 0 0; font-size: 11.5px; color: var(--faint); display: flex; align-items: center; gap: 6px; justify-content: center; }
.li-offhint a { color: var(--primary); font-weight: 600; }

/* -- dialog ----------------------------------------------------------- */
.li-back { position: fixed; inset: 0; background: rgba(10,14,22,.45); z-index: 40; }
.li-dlg { position: fixed; z-index: 41; top: 50%; left: 50%; transform: translate(-50%,-50%);
  width: 520px; max-width: calc(100vw - 32px); max-height: calc(100vh - 48px); display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
  box-shadow: 0 24px 64px rgba(16,24,40,.24); overflow: hidden; }
[data-theme=dark] .li-dlg { box-shadow: 0 24px 64px rgba(0,0,0,.6); }
.li-dlg .lh { display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 8px 0 16px; border-bottom: 1px solid var(--border); flex: none; }
.li-dlg .lh h3 { margin: 0; font-size: 14px; font-weight: 600; letter-spacing: -.005em; }
.li-dlg .lh .iconbtn { margin-left: auto; }
.li-dlg .lb { padding: 16px 16px 4px; overflow: auto; }
.li-fld { display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 5px 0 12px;
  border: 1px solid var(--btn-border); border-radius: var(--r-ctl); background: var(--surface); }
.li-fld:focus-within { border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
.li-fld > svg.i { width: 15px; height: 15px; color: var(--faint); flex: none; }
.li-fld input { flex: 1 1 auto; min-width: 0; border: 0; outline: 0; background: none; font-size: 14px; color: var(--text); }
.li-fld input::placeholder { color: var(--faint); }
.li-fld[data-bad="1"] { border-color: var(--red); }
.li-fld .li-paste { flex: none; height: 32px; padding: 0 11px; border-radius: 6px; border: 1px solid var(--border);
  background: var(--inset); color: var(--text-2); font-size: 12px; font-weight: 600; cursor: pointer; }
.li-fld .li-paste:hover { background: var(--row); }
.li-help { margin: 8px 0 0; font-size: 11.5px; color: var(--faint); }

/* resolved preview */
.li-prev { display: flex; gap: 11px; margin-top: 14px; padding: 11px 12px;
  background: var(--inset); border: 1px solid var(--border); border-radius: var(--r-ctl); }
.li-thumb { width: 38px; height: 38px; border-radius: 8px; background: var(--surface); border: 1px solid var(--border);
  display: grid; place-items: center; color: var(--muted); flex: none; }
.li-thumb svg.i { width: 16px; height: 16px; }
.li-pv { min-width: 0; flex: 1 1 auto; }
.li-site { font-size: 10.5px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--faint); }
.li-title { margin: 1px 0 3px; font-size: 13.5px; font-weight: 600; line-height: 1.35; color: var(--text);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
/* --muted on --inset is 4.43:1 in light (12 px needs 4.5); --faint is 4.81 / 5.65 — same fix class as 33b/34d/35b */
.li-meta { font-size: 12px; color: var(--faint); }
.li-meta .ok { color: var(--green-ink); font-weight: 600; }

/* skeleton */
.li-sk { margin-top: 14px; padding: 11px 12px; display: flex; gap: 11px;
  background: var(--inset); border: 1px solid var(--border); border-radius: var(--r-ctl); }
.li-sk i { display: block; height: 9px; border-radius: 5px; background: var(--border); animation: li-pulse 1.3s ease-in-out infinite; }
.li-sk .li-thumb { background: var(--surface); }
.li-sk .li-pv { display: flex; flex-direction: column; gap: 7px; padding-top: 3px; }
@keyframes li-pulse { 50% { opacity: .45; } }
.li-sk-line { margin: 10px 0 0; font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 8px; }

/* error */
.li-err { display: flex; gap: 9px; margin-top: 12px; padding: 10px 12px; border-radius: var(--r-ctl);
  background: var(--red-soft); color: var(--red); font-size: 12.5px; line-height: 1.5; }
.li-err svg.i { width: 15px; height: 15px; flex: none; margin-top: 1px; }
.li-err b { font-weight: 600; }

.li-legal { margin: 14px 0 0; font-size: 11.5px; line-height: 1.45; color: var(--faint); }
.li-dlg .lf { display: flex; align-items: center; gap: 8px; padding: 12px 16px 14px; flex: none; }
.li-ver { margin-right: auto; font: 11px var(--mono); font-feature-settings: normal; color: var(--faint); }
.li-dlg .lf .btn { min-width: 84px; }

@media (max-width: 700px) {
  .li-dlg { top: auto; bottom: 0; left: 0; transform: none; width: 100%; max-width: none; max-height: 92vh; border-radius: 16px 16px 0 0; border-bottom: 0; }
  .li-dlg .lh { height: 56px; padding: 0 8px 0 18px; }
  .li-dlg .lh::before { content: ""; position: absolute; top: 7px; left: 50%; width: 36px; height: 4px; margin-left: -18px; border-radius: 4px; background: var(--border-strong); }
  .li-dlg .lh h3 { margin-top: 8px; font-size: 15px; }
  .li-dlg .lb { padding: 14px 16px 2px; }
  .li-fld { height: 48px; }
  .li-fld input { font-size: 16px; }
  .li-fld .li-paste { height: 36px; }
  .li-dlg .lf { padding: 12px 16px calc(14px + env(safe-area-inset-bottom)); }
  .li-dlg .lf .btn { height: 46px; font-size: 14px; flex: 1; }
  .li-dlg .lf .btn.ghost { flex: 0 0 96px; }
  .li-ver { display: none; }
  /* entry B: the text link replaces the button on a phone */
  body.li-entry-link .acts-r .li-open { display: none; }
  .li-link { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 44px; padding: 0 10px;
    border: 0; background: none; color: var(--primary); font-size: 13px; font-weight: 600; }
  .li-link svg.i { width: 14px; height: 14px; }
}
@media (min-width: 701px) { .li-link { display: none; } }
/* entry A on a phone: full-width second row inside the drop zone */
@media (max-width: 700px) {
  .acts-r.li-3 { display: flex; flex-wrap: wrap; justify-content: center; width: 100%; max-width: 320px; }
  .acts-r.li-3 .btn { flex: 0 0 auto; }
  .acts-r.li-3 .li-open { flex: 1 1 100%; height: 44px; font-size: 14px; }
}

/* -- job card: fetching ------------------------------------------------ */
.li-prog { padding: 14px 13px 16px; }
.li-prog .line { display: flex; align-items: baseline; gap: 8px; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.li-prog .line b { color: var(--text); font-weight: 600; }
.li-prog .pbar { height: 6px; border-radius: 6px; background: var(--inset); margin-top: 8px; overflow: hidden; }
.li-prog .pbar i { display: block; height: 100%; background: var(--primary); border-radius: 6px; }
.li-prog .sub { margin: 9px 0 0; font-size: 11.5px; color: var(--faint); }

/* -- settings row ------------------------------------------------------ */
.li-set .chk { margin-left: 0; }
`;

  /* ---------------------------------------------------------------- sample data */
  const D = {
    yt: {
      url: "https://www.youtube.com/watch?v=FOSDEM2026x",
      site: "YouTube",
      title: "Conference talk",
      dur: "48:12",
      size: "~44 MB",
      file: "conference talk.m4a",
    },
    direct: {
      url: "https://cdn.example.org/podcasts/ep-142.mp3",
      site: "Direct audio",
      title: "Episode 142 — Local speech recognition, one year on",
      dur: "36:05",
      size: "33 MB",
      file: "Episode 142 — Local speech recognition, one year on.mp3",
    },
  };

  const ERR = {
    invalid: { url: "youtube.com/watch?v=FOSDEM2026x", msg: "That doesn’t look like a link. Paste the whole address, starting with https://", retry: false },
    "err-unsupported": { url: "https://example.org/articles/whisper-notes", msg: "No audio at that link. Try a YouTube, Vimeo or SoundCloud page, or a direct audio file.", retry: false },
    "err-removed": { url: "https://www.youtube.com/watch?v=FOSDEM2025x", msg: "This video is private or has been removed.", retry: false },
    "err-signin": { url: "https://www.youtube.com/watch?v=members-only", msg: "This one needs a signed-in account, and sign-in isn’t supported. Download the file and upload it instead.", retry: false },
    "err-bot": { url: "https://www.youtube.com/watch?v=FOSDEM2026x", msg: "YouTube is asking this machine to confirm it isn’t a bot. Try again in a few minutes — a newer yt-dlp usually fixes it.", retry: true },
    "err-long": { url: "https://www.youtube.com/watch?v=all-hands-2026", msg: "That’s 4 h 12 min. Links are limited to 3 hours — download the file and upload it instead.", retry: false },
    "err-large": { url: "https://cdn.example.org/archive/lecture-series.flac", msg: "That file is about 1.6 GB. Links are limited to 1 GB — download it and upload it instead.", retry: false },
    "err-noaudio": { url: "https://www.youtube.com/watch?v=silent-film", msg: "This video has no audio track.", retry: false },
    "err-network": { url: "https://www.youtube.com/watch?v=FOSDEM2026x", msg: "Couldn’t reach YouTube. Check this machine’s connection and try again.", retry: true },
  };

  /* ---------------------------------------------------------------- dialog markup */
  function dialog(state) {
    const isErr = state && state.startsWith("err-") || state === "invalid";
    const e = isErr ? ERR[state] : null;
    const d = state === "preview-direct" ? D.direct : D.yt;
    const url = e ? e.url : state === "empty" ? "" : state === "resolving" ? D.yt.url : d.url;

    let mid = "";
    if (state === "resolving") {
      mid = `<div class="li-sk" aria-hidden="true"><span class="li-thumb">${LINK}</span><div class="li-pv"><i style="width:34%"></i><i style="width:88%;height:11px"></i><i style="width:52%"></i></div></div>
        <p class="li-sk-line"><span class="spin"></span>Looking up the link…</p>`;
    } else if (state === "preview" || state === "preview-direct") {
      mid = `<div class="li-prev">
          <span class="li-thumb">${NOTE}</span>
          <div class="li-pv">
            <div class="li-site">${d.site}</div>
            <div class="li-title">${d.title}</div>
            <div class="li-meta">${d.dur} · ${d.size}</div>
          </div>
        </div>`;
    } else if (e) {
      mid = `<div class="li-err" role="alert">${ALERT}<div>${e.msg}</div></div>`;
    }

    const disabled = !state || state === "empty" || state === "resolving" || (e && !e.retry);
    const primary = e && e.retry ? "Try again" : "Transcribe";

    return `<div class="li-back" aria-hidden="true"></div>
    <div class="li-dlg" role="dialog" aria-modal="true" aria-labelledby="li-h" aria-describedby="li-legal">
      <div class="lh"><h3 id="li-h">Transcribe from a link</h3><button type="button" class="iconbtn" aria-label="Close">${X}</button></div>
      <div class="lb">
        <div class="li-fld"${state === "invalid" ? ' data-bad="1"' : ""}>
          ${LINK}
          <input type="url" inputmode="url" spellcheck="false" placeholder="Paste a link" aria-label="Link to the audio" value="${url}"${state === "invalid" ? ' aria-invalid="true" aria-describedby="li-err"' : ""}>
          <button type="button" class="li-paste">${url ? "Clear" : "Paste"}</button>
        </div>
        <p class="li-help">YouTube, Vimeo, SoundCloud, or a direct audio file.</p>
        ${mid}
        <p class="li-legal" id="li-legal">Only download content you have the right to use. The audio is fetched on this machine and never uploaded.</p>
      </div>
      <div class="lf">
        <span class="li-ver" title="Link downloads use yt-dlp. A newer version fixes sites that stopped working.">yt-dlp 2026.10.10</span>
        <button type="button" class="btn ghost">Cancel</button>
        <button type="button" class="btn primary"${disabled ? " disabled" : ""}>${primary}</button>
      </div>
    </div>`;
  }

  /* ---------------------------------------------------------------- job card markup */
  function fetchingCard() {
    return `<section class="card job" data-li-job aria-labelledby="li-h-job">
      <div class="ch jh">
        <span class="fic">${NOTE}</span>
        <div class="fname">
          <h2 class="fn" id="li-h-job" title="${D.yt.file}">${D.yt.file}</h2>
          <small><span class="jst run">● Fetching</span> · youtube.com · ${D.yt.dur}</small>
        </div>
        <div class="right"><button type="button" class="btn sm">Cancel</button></div>
      </div>
      <div class="li-prog" aria-live="polite">
        <div class="line"><b>Downloading… 43%</b><span class="mono" style="font-size:11.5px">· 19 MB / 44 MB · ~12 s left</span></div>
        <div class="pbar" role="progressbar" aria-label="Download progress" aria-valuenow="43" aria-valuemin="0" aria-valuemax="100"><i style="width:43%"></i></div>
        <p class="sub">Then it joins the queue like any other recording.</p>
      </div>
    </section>`;
  }

  function queuedCard() {
    return `<section class="card job" data-li-job aria-labelledby="li-h-job2">
      <div class="ch jh">
        <span class="fic">${NOTE}</span>
        <div class="fname">
          <h2 class="fn" id="li-h-job2" title="${D.yt.file}">${D.yt.file}</h2>
          <small><span class="jst wait">Queued · #2</span> · youtube.com · ${D.yt.dur} · just now</small>
        </div>
        <div class="right"><button type="button" class="btn sm">Cancel</button></div>
      </div>
      <div class="tbox">Waiting for the GPU · 1 job ahead.</div>
    </section>`;
  }

  function cancelledCard() {
    return `<section class="card job" data-li-job aria-labelledby="li-h-job3">
      <div class="ch jh">
        <span class="fic">${NOTE}</span>
        <div class="fname">
          <h2 class="fn" id="li-h-job3" title="${D.yt.file}">${D.yt.file}</h2>
          <small><span class="jst wait">Cancelled</span> · youtube.com · ${D.yt.dur}</small>
        </div>
      </div>
      <div class="tbox">The download was cancelled. Nothing was saved, and no transcript was made.</div>
      <div class="acts"><button type="button" class="btn sm">Delete</button><button type="button" class="btn sm primary push">Upload another</button></div>
    </section>`;
  }

  /* ---------------------------------------------------------------- apply */
  function applyEntry() {
    const row = document.querySelector("#p-transcribe .newcard .acts-r");
    const dz = document.querySelector("#p-transcribe .newcard .dz");
    if (!row || !dz) return;
    document.body.classList.toggle("li-entry-link", S.entry === "link");
    if (S.off) {
      document.querySelectorAll("#li-entry").forEach((n) => n.remove());
      if (S.hintOff && !document.querySelector("#li-offhint")) {
        const p = document.createElement("p");
        p.id = "li-offhint";
        p.className = "li-offhint";
        p.innerHTML = `${ALERT}Link import is off — <a href="#/system?tab=storage">turn it on in Settings</a>`;
        row.after(p);
      }
      return;
    }
    document.querySelector("#li-offhint")?.remove();
    if (S.entry === "btn") {
      if (!row.querySelector("#li-entry")) {
        row.classList.add("li-3");
        const b = document.createElement("button");
        b.type = "button";
        b.id = "li-entry";
        b.className = "btn ghost li-open";
        b.innerHTML = `${LINK}From a link`;
        row.appendChild(b);
      }
      document.querySelectorAll(".li-link").forEach((n) => n.remove());
    } else if (S.entry === "link") {
      row.classList.remove("li-3");
      document.querySelectorAll("#li-entry").forEach((n) => n.remove());
      if (!dz.querySelector(".li-link")) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "li-link";
        b.innerHTML = `${LINK}From a link`;
        row.after(b);
      }
    }
  }

  function applyDialog() {
    const cur = document.querySelector("#li-dlgwrap");
    if (!S.dialog) { cur?.remove(); return; }
    if (cur && cur.dataset.state === S.dialog) return; /* idempotent: no flicker on the 600 ms tick */
    cur?.remove();
    const w = document.createElement("div");
    w.id = "li-dlgwrap";
    w.dataset.state = S.dialog;
    w.innerHTML = dialog(S.dialog);
    document.body.appendChild(w);
  }

  function applyJob() {
    const col = document.querySelector("#p-transcribe .col");
    if (!col) return;
    const real = col.querySelector(".card.job, .card.emptycard");
    const existing = document.querySelector("[data-li-job]");
    if (!S.job) {
      existing?.remove();
      if (real) real.style.display = "";
      return;
    }
    if (real) real.style.display = "none";
    if (existing && existing.dataset.state === S.job && existing.previousElementSibling === real) return;
    existing?.remove();
    const html = S.job === "fetching" ? fetchingCard() : S.job === "queued" ? queuedCard() : cancelledCard();
    const host = real?.parentElement ?? col;
    const tmp = document.createElement("div");
    tmp.innerHTML = html;
    const node = tmp.firstElementChild;
    node.dataset.state = S.job;
    host.insertBefore(node, real ?? null);
  }

  function applyHist() {
    const tr = document.querySelector("#p-history tbody tr, main#p-history tbody tr");
    if (!tr) return;
    if (!S.hist) { tr.removeAttribute("data-li-row"); return; }
    if (tr.getAttribute("data-li-row") === "1") return;
    tr.setAttribute("data-li-row", "1");
    const cells = tr.querySelectorAll("td");
    if (cells.length < 8) return;
    cells[1].innerHTML = `<div class="fcell"><a href="#/job/li">${D.yt.file}</a></div>`;
    cells[2].textContent = D.yt.dur;
    cells[3].textContent = "Auto";
    cells[5].innerHTML = "—";
    cells[6].innerHTML = `<span class="status run"><span class="dot"></span>fetching · 43%</span>`;
    cells[7].innerHTML = `<div class="rowacts"><button type="button" class="btn sm">Cancel</button><a class="btn sm" href="#/job/li">Open</a><button type="button" class="iconbtn" aria-label="More actions"><svg class="i" aria-hidden="true"><use href="#i-more"/></svg></button></div>`;
  }

  function applySettings() {
    const existing = document.querySelector("[data-li-set]");
    if (!S.settings) { document.querySelectorAll("[data-li-set]").forEach((n) => n.remove()); return; }
    if (existing) return;
    const dt = [...document.querySelectorAll("dl.kv dt")].find((n) => n.textContent.trim() === "Quiet speech");
    if (!dt) return;
    const dd = dt.nextElementSibling;
    const on = !S.off;
    const mk = (tag, html) => {
      const el = document.createElement(tag);
      el.setAttribute("data-li-set", "1");
      el.className = "li-set";
      el.innerHTML = html;
      return el;
    };
    const dt2 = mk("dt", `<label for="set-link">Link import</label>`);
    const dd2 = mk("dd", `<span class="chk"><input id="set-link" type="checkbox"${on ? " checked" : ""}><span>${on ? "On" : "Off"}</span></span>
      <span class="sub">Fetch the audio from a link on this machine with yt-dlp · up to 3 h / 1 GB. Off hides “From a link”.</span>`);
    dd.after(dt2, dd2);
  }

  const apply = () => {
    try {
      applyEntry();
      applyDialog();
      applyJob();
      applyHist();
      applySettings();
      window.__S36_APPLIED = true;
    } catch (e) {
      console.log("!! 36 inject", e.message);
    }
  };

  const st = document.createElement("style");
  st.id = "li-css";
  st.textContent = CSS;
  document.head.appendChild(st);
  apply();
  setInterval(apply, 600);
})();
