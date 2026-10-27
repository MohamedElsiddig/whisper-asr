/* #52b — Search folds into History: one bar + filters, injected on the real History page (design only).
 * Empty field = today's job table (+ Model, Source columns). A query = the same rows, filtered to recordings that
 * match by file name OR by what was said, each with up to 3 snippet links (#35b anatomy) under the row.
 * window.__S52 = { q: "" | "budget", meaning: false }. Rows are the REAL jobs (GET /api/jobs); snippets are SAMPLE. */
(async () => {
  const o = window.__S52 || {};
  const q = o.q || "";
  const ICON = (id) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${id}"></use></svg>`;
  const jobs = (await (await fetch("/api/jobs")).json()).items || [];
  const fmtD = (s) => { const d = new Date(s); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) + " " + d.toTimeString().slice(0, 5); };
  const dur = (s) => { const m = Math.floor(s / 60), r = (s - m * 60).toFixed(1).padStart(4, "0"); return `${String(m).padStart(2, "0")}:${r}`; };
  const lang = (j) => ({ ar: "Arabic", en: "English" }[j.language] || j.language) + (j.language_source === "detected" ? "" : "");
  const SRC = { record: "Recording", upload: "Upload", link: "Link", call: "Call", dictation: "Dictation" };
  const src = (j) => (j.source === "record" && j.channels === 2 ? "Call" : SRC[j.source] || j.source);
  const model = (j) => ({ "large-v3": "Large-v3", "large-v3-turbo": "Turbo", turbo: "Turbo" }[j.model] || j.model || "—");
  const SNIP = [
    [["03:12", "word", "…before we lock the <mark>budget</mark> for the fourth quarter…"], ["11:40", "word", "…the <mark>budget</mark> line for hosting doubled…"], ["18:05", "meaning", "…how much we can spend on the launch…"]],
    [["01:02", "word", "…send me the <mark>budget</mark> sheet after the call…"]],
    [],
  ];
  const st = document.createElement("style");
  st.textContent = `.s52b #p-history > .card:not(.h52){display:none}
  .h52 .b52bar{display:flex;align-items:center;gap:10px;padding:10px 13px;flex-wrap:wrap}
  .h52 .b52bar .field{flex:1;min-width:280px;max-width:640px;height:32px}.h52 .b52bar .field input{font-size:13px}
  .h52 .flt{display:flex;align-items:center;gap:8px;padding:0 13px 10px;border-bottom:1px solid var(--border);flex-wrap:wrap}
  .h52 .flt .seg{padding:3px;gap:3px;border-radius:9px}.h52 .flt .seg button{height:24px;padding:0 11px;font-size:12px;border-radius:6px}
  .h52 .flt .sel{height:32px}.h52 .flt .clr{margin-left:auto;font-size:12px;color:var(--muted)}
  .h52 .cnt{padding:9px 13px;font-size:12px;color:var(--muted);border-bottom:1px solid var(--border)}.h52 .cnt b{color:var(--text)}
  .h52 tr.sn td{padding-top:0;border-top:0}.h52 .snl{display:grid;gap:4px;padding:0 0 10px}
  .h52 .snl a{display:flex;align-items:center;gap:10px;font-size:12.5px;color:var(--text-2);padding:3px 6px;border-radius:6px}.h52 .snl a:hover{background:var(--inset)}
  .h52 .snl .ts{font:500 11px var(--mono);color:var(--primary);background:var(--primary-soft);border-radius:5px;padding:2px 6px;min-width:44px;text-align:center}
  .h52 .snl .k{font-size:10.5px;font-weight:600;border-radius:5px;padding:1px 6px;border:1px solid}.h52 .snl .k.word{color:var(--primary);border-color:var(--primary-soft-border)}.h52 .snl .k.meaning{color:var(--violet);border-color:color-mix(in srgb,var(--violet) 40%,transparent)}
  .h52 .snl mark{background:color-mix(in srgb,var(--amber) 22%,transparent);color:inherit;border-radius:3px;padding:0 1px}
  .h52 .mchip{font:500 10.5px var(--mono);color:var(--muted);margin-left:8px}
  .h52 .samp{white-space:nowrap;font:600 10px var(--mono);color:var(--amber);border:1px dashed var(--amber);border-radius:5px;padding:1px 5px;margin-left:8px}
  @media (max-width:700px){.h52 .b52bar .field{min-width:0;flex-basis:100%;height:44px}.h52 .b52bar .field input{font-size:16px}
   .h52 .flt .seg{flex-basis:100%}.h52 .flt .seg button{flex:1;height:34px}.h52 .flt .sel{flex:1;height:40px;min-width:40%}}`;
  document.head.appendChild(st);
  document.body.classList.add("s52b");
  const shown = q ? jobs.filter((j, i) => SNIP[i] && SNIP[i].length) : jobs;
  const rows = shown.map((j) => {
    const i = jobs.indexOf(j); const sn = q ? SNIP[i] || [] : [];
    return `<tr><td class="mono">${fmtD(j.created_at)}</td><td class="wrap"><div class="fcell"><a href="#/job/${j.id}"><span>${j.filename}</span></a>${sn.length ? `<span class="mchip">${sn.length} match${sn.length > 1 ? "es" : ""}</span>` : ""}</div></td>
      <td class="num mono">${dur(j.audio_sec)}</td><td>${lang(j)}</td><td class="muted">${model(j)}</td><td class="muted">${src(j)}</td><td class="num"><b>${j.speed_x ? j.speed_x.toFixed(1) + "×" : "—"}</b></td>
      <td><span class="status ok"><span class="dot"></span>ok</span></td><td class="num"><div class="rowacts"><a class="btn sm" href="#/job/${j.id}">Open</a><a class="btn sm">.txt</a><button class="iconbtn" aria-label="More">${ICON("more")}</button></div></td></tr>` +
      (sn.length ? `<tr class="sn"><td></td><td colspan="8"><div class="snl">${sn.map(([t, k, x]) => `<a href="#/job/${j.id}?t=0"><span class="ts">${t}</span>${o.meaning ? `<span class="k ${k}">${k}</span>` : ""}<span dir="auto">${x}</span></a>`).join("")}</div></td></tr>` : "");
  }).join("");
  const card = document.createElement("section");
  card.className = "card h52"; card.setAttribute("aria-labelledby", "h52-h");
  card.innerHTML = `<div class="ch"><h2 id="h52-h">All recordings</h2><span class="note left">newest first</span><button type="button" class="btn sm" style="margin-left:auto">${ICON("dl")}Export CSV</button></div>
    <div class="b52bar" role="search"><label class="field">${ICON("search")}<span class="sr">Search</span><input type="search" placeholder="Search file names and what was said" value="${q}"></label>
      <label class="mean"><span class="sw-lab">Search by meaning</span><span class="sw2"><input type="checkbox" role="switch" aria-label="Search by meaning" ${o.meaning ? "checked" : ""}><i></i></span></label></div>
    <div class="flt"><div class="seg" role="group" aria-label="Language"><button aria-pressed="true">All</button><button>Arabic</button><button>English</button></div>
      <select class="sel" aria-label="Date"><option>Any time</option></select><select class="sel" aria-label="Model"><option>Any model</option></select>
      <select class="sel" aria-label="Source"><option>Any source</option></select><select class="sel" aria-label="Status"><option>All statuses</option></select>
      ${q ? `<a class="clr" href="#/history">Clear</a>` : ""}</div>
    ${q ? `<div class="cnt"><b>${shown.length} recordings</b> · ${SNIP.flat().length} matches for “${q}”<span class="samp">snippets = SAMPLE</span></div>` : ""}
    <div class="tw"><table class="dt"><thead><tr><th>Date</th><th>File</th><th class="num">Duration</th><th>Language</th><th>Model</th><th>Source</th><th class="num">Speed</th><th>Status</th><th class="num"><span class="sr">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="cnt" style="border:0">Showing ${shown.length} of ${jobs.length} recordings</div>`;
  document.querySelector("#p-history").prepend(card);
  window.__S52_APPLIED = true;
})();
