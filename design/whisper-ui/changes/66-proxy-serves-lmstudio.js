/* #66 — The LM Studio proxy serves AS LM Studio (owner, 31 Oct: "expose /api/v1/chat and all other LM Studio endpoints").
 * Design prototype only: injected into the live, BUILT proxy card (#ha-proxy, web/src/components/LmProxy.tsx is never
 * edited). Static DOM edits for screenshots; the review script freezes GET /api/lm-proxy so React never re-renders under it.
 *
 *   window.P66.apply({ steps: "abcf", stored: "A"|"B", read: "A"|"B", open: true|false })
 *
 * a  header: "LM Studio proxy" + "serves as LM Studio for Home Assistant and other apps" (was "Conversation proxy (LM Studio)")
 * b  "Passed through" row → "Serves" row: three plain lines (Forwarded / With Manage models / Never) + a closed
 *    disclosure "Show every route (N)" with the grouped route table
 * c  the load switch row: "Manage models" — "Let callers load, unload and download models" (download is new under it)
 * d  owner choice — stored responses: A read + cancel forwarded, DELETE never (recommended) · B DELETE forwarded too
 * e  owner choice — read surface: A every GET under /api/v0/ and /api/v1/ (recommended) · B an explicit list only
 * f  footer: "LM Studio clients" URL (no /v1) + Recent requests names for the new routes
 * (d and e only change what b's lines and table say, so they are drawn through b.)
 */
(function () {
  const CSS = `
#ha-proxy .p66-hide{display:none!important}
#ha-proxy .kv>dt.p66-x{align-items:flex-start}
#ha-proxy .p66-serves{display:flex;flex-direction:column;gap:7px;align-items:stretch}
#ha-proxy .p66-ln{display:grid;grid-template-columns:150px minmax(0,1fr);gap:10px;align-items:baseline;line-height:1.45}
#ha-proxy .p66-st{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;white-space:nowrap}
#ha-proxy .p66-st svg{width:13px;height:13px;flex:none;position:relative;top:2px;align-self:flex-start}
#ha-proxy .p66-st.fw{color:var(--green-ink)}
#ha-proxy .p66-st.mg{color:var(--amber)}
#ha-proxy .p66-st.nv{color:var(--red)}
#ha-proxy .p66-ln code,#ha-proxy .p66-rt code{font-family:var(--mono);font-size:11.5px;overflow-wrap:anywhere}
#ha-proxy .p66-det{margin-top:2px}
#ha-proxy .p66-det>summary{display:inline-flex;align-items:center;gap:6px;min-height:32px;cursor:pointer;color:var(--primary);font-weight:600;font-size:12.5px;list-style:none;border-radius:var(--r-ctl);padding:0 2px}
#ha-proxy .p66-det>summary::-webkit-details-marker{display:none}
#ha-proxy .p66-det>summary svg{width:12px;height:12px;transition:transform .15s}
#ha-proxy .p66-det[open]>summary svg{transform:rotate(90deg)}
#ha-proxy .p66-det>summary:focus-visible{outline:2px solid var(--primary);outline-offset:2px}
#ha-proxy .p66-tw{margin-top:6px;border:1px solid var(--border);border-radius:var(--r-ctl);overflow:hidden;background:var(--surface)}
#ha-proxy .p66-rt{width:100%;border-collapse:collapse;font-size:12px}
#ha-proxy .p66-rt th,#ha-proxy .p66-rt td{padding:6px 10px;text-align:left;border-bottom:1px solid var(--row);vertical-align:top}
#ha-proxy .p66-rt thead th{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--faint);background:var(--inset)}
#ha-proxy .p66-rt tr.g th{background:var(--inset);color:var(--text);font-size:11.5px;font-weight:600;text-transform:none;letter-spacing:0}
#ha-proxy .p66-rt tr.g th small{font-weight:400;color:var(--muted);margin-left:6px}
#ha-proxy .p66-rt tr:last-child td{border-bottom:0}
#ha-proxy .p66-rt td.w{width:28%;color:var(--text)}
#ha-proxy .p66-rt td.s{width:150px;white-space:nowrap}
#ha-proxy .p66-rt .m{display:inline-block;min-width:44px;margin-right:6px;font-family:var(--mono);font-size:10.5px;font-weight:600;color:var(--muted)}
#ha-proxy .p66-rt .new{display:inline-flex;align-items:center;height:16px;padding:0 6px;margin-left:6px;border-radius:var(--r-pill);border:1px dashed var(--violet);color:var(--violet);font-size:10px;font-weight:600}
#ha-proxy .p66-foot{padding:8px 10px;font-size:11.5px;color:var(--muted);background:var(--inset);border-top:1px solid var(--row)}
#ha-proxy .p66-choice{display:inline-flex;align-items:center;margin-left:6px;height:16px;padding:0 6px;border-radius:var(--r-pill);background:var(--amber-soft);color:var(--amber);font-size:10px;font-weight:600}
#ha-proxy .p66-oth{display:block;margin-top:2px;font-size:12px;color:var(--muted)}
@media (max-width:700px){
  #ha-proxy .p66-ln{grid-template-columns:minmax(0,1fr);gap:1px}
  #ha-proxy .p66-rt,#ha-proxy .p66-rt tbody{display:block;width:100%}
  #ha-proxy .p66-rt thead{display:none}
  #ha-proxy .p66-rt tr:not(.g){display:grid;grid-template-columns:minmax(0,1fr) max-content;column-gap:10px;border-bottom:1px solid var(--row);padding:6px 10px}
  #ha-proxy .p66-rt tr:not(.g) td{border:0;padding:0;width:auto}
  #ha-proxy .p66-rt td.w{grid-column:1;font-weight:600}
  #ha-proxy .p66-rt td.s{grid-column:2;grid-row:1;white-space:nowrap;display:block;width:max-content!important}
  #ha-proxy .p66-rt td.w,#ha-proxy .p66-rt td.r{display:block}
  #ha-proxy .p66-rt td.r{grid-column:1 / -1;padding-top:2px}
  #ha-proxy .p66-rt tr.g{display:block}
  #ha-proxy .p66-rt tr.g th{display:block;padding:6px 10px}
  #ha-proxy .p66-det>summary{min-height:44px}
}
`;
  const I = {
    tick: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8.5l3.2 3L13 4.5"/></svg>',
    sw: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="1.5" y="4.5" width="13" height="7" rx="3.5"/><circle cx="11" cy="8" r="2" fill="currentColor"/></svg>',
    x: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
    chev: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5L10.5 8 6 12.5"/></svg>',
  };
  const ST = {
    fw: `<span class="p66-st fw">${I.tick}Forwarded</span>`,
    sw: `<span class="p66-st mg">${I.sw}With Manage models</span>`,
    nv: `<span class="p66-st nv">${I.x}Never</span>`,
  };
  /** The table's status words are shorter (the column is narrow on a phone). */
  const STT = { fw: ST.fw, sw: `<span class="p66-st mg">${I.sw}Needs switch</span>`, nv: ST.nv };
  const NEW = '<span class="new" title="Not forwarded today — new with this change">new</span>';
  const c = (s) => `<code>${s.replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch])}</code>`;

  /** The grouped route table, from the two owner choices. Rows: [what, method, route, status, isNew]. */
  function groups(o) {
    const g = [];
    g.push(["Chat and text", "they load a model, so they take turns with the listeners on the GPU", [
      ["Conversations", "POST", "/v1/chat/completions", "fw"],
      ["Completions", "POST", "/v1/completions", "fw"],
      ["Responses", "POST", "/v1/responses", "fw"],
      ["Messages (Anthropic)", "POST", "/v1/messages", "fw"],
      ["LM Studio chat", "POST", "/api/v1/chat", "fw", true],
      ["Chat, older API (v0)", "POST", "/api/v0/chat/completions", "fw", true],
      ["Completions, older API (v0)", "POST", "/api/v0/completions", "fw", true],
      ["Embeddings", "POST", "/v1/embeddings", "fw", true],
      ["Embeddings, older API (v0)", "POST", "/api/v0/embeddings", "fw", true],
    ]]);
    g.push(["Stored responses", "answers LM Studio keeps", [
      ["Read a stored response", "GET", "/v1/responses/{id}", "fw", true],
      ["Stop a running response", "POST", "/v1/responses/{id}/cancel", "fw", true],
      ["Delete a stored response", "DELETE", "/v1/responses/{id}", o.stored === "B" ? "fw" : "nv", o.stored === "B"],
    ]]);
    const reads = o.read === "B"
      ? [
          ["Model list", "GET", "/v1/models · /v1/models/{id}", "fw"],
          ["Model details", "GET", "/api/v0/models · /api/v0/models/{id} · /api/v1/models", "fw"],
          ["Download progress", "GET", "/api/v1/models/download/status/{job}", "fw"],
          ["Any other LM Studio read", "GET", "/api/v0/… · /api/v1/…", "nv"],
        ]
      : [
          ["Model list", "GET", "/v1/models · /v1/models/{id}", "fw"],
          ["Anything LM Studio lets you look at", "GET", "/api/v0/… · /api/v1/… (models, download progress, and reads LM Studio adds later)", "fw", true],
        ];
    g.push(["Looking things up", "reads change nothing", reads]);
    g.push(["Managing models", "only while Manage models is on", [
      ["Load a model", "POST", "/api/v1/models/load", "sw"],
      ["Unload a model", "POST", "/api/v1/models/unload", "sw"],
      ["Download a model", "POST", "/api/v1/models/download", "sw", true],
    ]]);
    g.push(["Never", "", [
      [o.stored === "B" ? "Any other delete" : "Any delete", "DELETE", "every route", "nv"],
      ["LM Studio settings and any other change", "OTHER", "any write not listed above", "nv"],
    ]]);
    return g;
  }

  function servesRow(o) {
    const n = groups(o).reduce((a, [, , rows]) => a + rows.length, 0);
    const neverTxt = o.stored === "B"
      ? `Deleting (except stored responses) and changing LM Studio's settings.`
      : `Deleting anything, stored responses too, and changing LM Studio's settings.`;
    const fwTxt = o.read === "B"
      ? `Chat, completions, embeddings and stored responses — OpenAI-compatible (${c("/v1/…")}), Anthropic Messages and LM Studio's own API (${c("/api/v1/chat")}, ${c("/api/v0/…")}). Model info from a fixed list.`
      : `Everything LM Studio answers — OpenAI-compatible (${c("/v1/…")}), Anthropic Messages and LM Studio's own API (${c("/api/v1/chat")}, ${c("/api/v0/…")}), including any read.`;
    const rows = groups(o).map(([name, hint, rs]) => `
      <tr class="g"><th colspan="3" scope="colgroup">${name}${hint ? `<small>${hint}</small>` : ""}</th></tr>
      ${rs.map(([w, m, r, s, isNew]) => `<tr><td class="w">${w}${isNew ? NEW : ""}</td><td class="r"><span class="m">${m}</span>${c(r)}</td><td class="s">${STT[s]}</td></tr>`).join("")}`).join("");
    return `
      <div class="p66-ln">${ST.fw}<span>${fwTxt}</span></div>
      <div class="p66-ln">${ST.sw}<span>Loading, unloading and downloading models — only while <b>Manage models</b> is on.</span></div>
      <div class="p66-ln">${ST.nv}<span>${neverTxt}</span></div>
      <details class="p66-det"${o.open ? " open" : ""}>
        <summary>${I.chev}Show every route (${n})</summary>
        <div class="p66-tw">
          <table class="p66-rt">
            <caption class="sr-only" style="position:absolute;left:-9999px">What the proxy forwards to LM Studio</caption>
            <thead><tr><th scope="col">What</th><th scope="col">Route</th><th scope="col">Passed to LM Studio</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
          <div class="p66-foot">The caller's key is never sent to LM Studio and the query string is dropped. Routes marked <span class="new" style="margin:0">new</span> are refused today (review marker only — not built).</div>
        </div>
      </details>`;
  }

  const findDt = (card, text) => [...card.querySelectorAll(".kv > dt")].find((d) => d.textContent.trim().startsWith(text));

  function apply(o) {
    o = Object.assign({ steps: "", stored: "A", read: "A", open: false }, o || {});
    if (!document.getElementById("p66-css")) {
      const s = document.createElement("style"); s.id = "p66-css"; s.textContent = CSS; document.head.appendChild(s);
    }
    const card = document.getElementById("ha-proxy");
    if (!card) return false;
    const has = (k) => o.steps.includes(k);

    if (has("a")) {
      const h = card.querySelector(".ch h2");
      const note = card.querySelector(".ch .note.left");
      if (h) h.textContent = "LM Studio proxy";
      if (note) note.textContent = "serves as LM Studio for Home Assistant and other apps";
      const t = card.querySelector('.ch input[aria-label="Conversation proxy on"]');
      if (t) t.setAttribute("aria-label", "LM Studio proxy on");
    }

    if (has("b")) {
      const dt = findDt(card, "Passed through");
      if (dt) {
        const dd = dt.nextElementSibling;
        dt.classList.add("p66-hide"); dd.classList.add("p66-hide");
        const ndt = document.createElement("dt"); ndt.textContent = "Serves"; ndt.className = "p66-x";
        const ndd = document.createElement("dd"); ndd.className = "block p66-serves p66-x"; ndd.innerHTML = servesRow(o);
        dd.after(ndt, ndd);
      }
    }

    if (has("c")) {
      const dt = findDt(card, "Load and unload");
      if (dt) {
        const lab = dt.querySelector("label") || dt;
        lab.textContent = "Manage models";
        const dd = dt.nextElementSibling;
        const b = dd.querySelector("b");
        if (b) b.textContent = "Let callers load, unload and download models";
        const sub = dd.querySelector(".sub");
        if (sub) sub.textContent = "Off: these are refused. A download uses disk space on LM Studio's machine. Nothing is unloaded mid-answer.";
      }
    }

    if (has("f")) {
      const foot = card.querySelector(".lmp-pfoot > div");
      const urlCode = foot && [...foot.querySelectorAll(".ha-cp")].find((x) => x.querySelector(".lab")?.textContent === "URL");
      if (urlCode && !foot.querySelector(".p66-lms")) {
        const u = urlCode.querySelector("code").textContent.replace(/\/v1\/?$/, "");
        const row = document.createElement("span");
        row.className = "ha-cp p66-lms";
        row.innerHTML = `<span class="lab">Other apps</span><code>${u}</code><button type="button" class="btn sm" aria-label="Copy the LM Studio address">Copy</button>`;
        const hint = document.createElement("span");
        hint.className = "p66-oth";
        hint.textContent = "Point any LM Studio or OpenAI client here (OpenAI clients add /v1). Same API key.";
        urlCode.after(row, hint);
      }
      const W = { native_chat: "LM Studio chat", v0_chat: "Chat (v0)", v0_completions: "Completions (v0)", embeddings: "Embeddings", v0_embeddings: "Embeddings (v0)",
        response_get: "Read response", response_cancel: "Stop response", response_delete: "Delete response", download: "Download model", native_read: "Model info" };
      // o.recent = the route keys of GET /api/lm-proxy's `recent`, in order (the built table renders them as "Other")
      [...card.querySelectorAll(".lmp-rq tbody td:nth-child(3)")].forEach((td, i) => {
        const k = (o.recent || [])[i];
        if (k && W[k]) td.textContent = W[k];
      });
      for (const r of card.querySelectorAll(".lmp-rq .tres")) if (r.textContent === "Refused · Load and unload is off") r.textContent = "Refused · Manage models is off";
    }
    window.__S52_APPLIED = true;
    return true;
  }

  window.P66 = { apply, groups };
  if (window.__S52) apply(window.__S52);
})();
