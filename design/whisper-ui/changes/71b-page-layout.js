/**
 * #71-1b — page layout so every System section is reachable without long scrolling (PROPOSED, review only).
 * Built on the owner's 71-1 = C (today's card grouping + an "On this tab:" jump row). Injected into the real page by
 * tools/p71b-review.cjs; never imported by the app. DOM moves and CSS only; no request, no data change.
 *
 *   window.__S52 = { v: "a" | "b" | "c" | "ac" | "d", sel: "<card title to open in d>", tab: "<tab id>" }
 *
 *   a  · two columns + sticky jump row: cards packed into both desktop columns (shortest column first), the jump row
 *        sticks with the tab strip and marks the section in view
 *   b  · collapsible sections: every card folds to a one-line summary (state + key value); only the first is open
 *   c  · compact: tighter rows, long explanatory text behind an ⓘ per card
 *   ac · a + c together
 *   d  · fresh layout, "overview + detail": an in-page section list (one tile per section: state + key value) on the
 *        left, only the selected section on the right; phone: tiles in a 2-column grid above the open section
 */
(function () {
  const o = window.__S52 || {};
  const V = o.v || "a";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const el = (h) => { const t = document.createElement("template"); t.innerHTML = h.trim(); return t.content.firstElementChild; };
  const phone = innerWidth <= 700;
  const panel = $$(".stpanel").find((p) => !p.hidden);
  const cards = () => $$("section.card", panel).filter((c) => !c.parentElement.closest("section.card") && c.style.display !== "none");
  const title = (c) => ($(":scope > .ch h2, :scope > form > .ch h2", c)?.textContent || "").trim();
  const short = (t) => ({ "Home Assistant (Wyoming)": "Home Assistant", "Document generation": "Documents", "Document prompts": "Prompts", "Voices · text-to-speech": "Voices" })[t] || t;

  const css = `
.p71b-jump{display:flex;gap:4px;flex-wrap:wrap;align-items:center;width:100%;margin-top:8px}
.p71b-jump .l{font-size:12px;color:var(--muted);margin-right:4px}
.p71b-jump a{font-size:12px;height:28px;display:inline-flex;align-items:center;padding:0 10px;border-radius:7px;background:var(--surface);border:1px solid var(--border);color:var(--text-2);font-weight:500;text-decoration:none}
.p71b-jump a.on{background:var(--primary-soft);border-color:var(--primary-soft-border);color:var(--primary);font-weight:600}
@media (max-width:700px){.p71b-jump a{height:36px}}
.p71b-cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;align-items:start}
.p71b-cols>div{display:grid;gap:14px;min-width:0;align-content:start}
.p71b-cols section.card{container-type:inline-size}
.p71b-sum{font-size:12px;color:var(--muted);font-weight:400;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.p71b-chev{border:0;background:none;color:var(--muted);width:30px;height:30px;display:grid;place-items:center;border-radius:6px;font-size:14px;cursor:pointer;margin-left:auto}
.p71b-fold>.ch{border-bottom:0}
.p71b-st{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;white-space:nowrap}
.p71b-st:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}
.p71b-st.ok{color:var(--green-ink)}.p71b-st.warn{color:var(--amber)}.p71b-st.bad{color:var(--red)}.p71b-st.off{color:var(--muted)}.p71b-st.off:before{background:none;border:1.5px solid currentColor;width:5px;height:5px}
.p71bc .kv dt,.p71bc .kv dd{padding-top:5px!important;padding-bottom:5px!important}
.p71bc .ch{min-height:38px}
.p71bc .syssec{margin-top:2px!important}
.p71bc .stpanel{gap:10px!important}
.p71bc .sysgrid{gap:10px!important}
.p71bc .hint:not(.ak-empty),.p71bc .mnote,.p71bc .whint,.p71bc .tmnote,.p71bc .ak-lead,.p71bc .ak-reqh:not(.ak-nopw),.p71bc .ak-note,.p71bc .foot,.p71bc .tts-g>p,.p71bc .kv dd>.sub[id$="-h"],.p71bc .kv dd .pw,.p71bc .dfoot,.p71bc #ha-card .sempty>p,.p71bc .ha .hint{display:none!important}
.p71b-i{border:1px solid var(--border);background:var(--surface);color:var(--muted);width:22px;height:22px;border-radius:50%;font:600 12px/20px Georgia,serif;text-align:center;padding:0;cursor:help;flex:none}
.p71d{display:grid;grid-template-columns:300px minmax(0,1fr);gap:18px;align-items:start}
.p71d-nav{position:sticky;top:76px;display:grid;gap:6px}
.p71d-g{font-size:10.5px;font-weight:600;letter-spacing:.05em;text-transform:uppercase;color:var(--faint);margin:8px 2px 0}
.p71d-g:first-child{margin-top:0}
.p71d-t{display:grid;gap:3px;text-align:left;width:100%;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--surface);box-shadow:var(--shadow);cursor:pointer;color:var(--text);min-height:44px}
.p71d-t b{font-size:13px;display:flex;align-items:center;gap:8px}.p71d-t b .p71b-st{margin-left:auto}
.p71d-t small{font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.p71d-t[aria-current=true]{border-color:var(--primary);background:var(--primary-soft);box-shadow:0 0 0 1px var(--primary)}
/* The detail pane always takes the whole width beside the tile list. Some System panels are a 2-column .sysgrid
   (Storage & access, Connections); d's wrapper must span both columns or the pane is squeezed into one (~650 px at
   2560) and wide tables are clipped. No max-width cap: sections with tables need the room. */
.p71d{grid-column:1/-1;width:100%;min-width:0}
.p71d-main{display:grid;gap:14px;min-width:0;grid-template-columns:minmax(0,1fr)}
.p71d-main>section.card{container-type:inline-size;container-name:syscard;width:100%;max-width:none;grid-column:1/-1;min-width:0}
/* Wide tables scroll inside their own box on small screens instead of clipping. */
.p71d-main .tw{overflow-x:auto;max-width:100%}
@media (max-width:700px){.p71d{grid-template-columns:1fr;gap:12px}.p71d-nav{position:static;grid-template-columns:1fr 1fr}.p71d-g{display:none}.p71d-t{padding:8px 10px}.p71d-t b{font-size:12.5px}}
`;
  let st = $("#p71b-css");
  if (!st) { st = document.createElement("style"); st.id = "p71b-css"; document.head.appendChild(st); }
  st.textContent = css;

  // ---- one-line summary per section: [tone, state word, key value]
  function summary(c) {
    const t = title(c);
    const txt = (s) => ($(s, c)?.textContent || "").replace(/\s+/g, " ").trim();
    const tone = (s) => (/ok|ready|running|installed|allowed|healthy/i.test(s) ? "ok" : /warn|not set|missing|restart/i.test(s) ? "warn" : /bad|offline|fail|reject/i.test(s) ? "bad" : "off");
    const cap = (s) => s.replace(/^./, (x) => x.toUpperCase());
    switch (t) {
      case "This machine": { const w = txt(".wstate .wsdot") || txt(".wstate .p71-st"); return [tone(w), /ready/i.test(w) ? "Ready" : cap(w.split("·")[0] || "—"), txt(".det li span:nth-child(2)")]; }
      case "Dictation": { const d = $$(".kv dd", c)[0]; const key = d ? (d.querySelector(".kbd, .pill, code, kbd")?.textContent || d.textContent).replace("Change", "").trim() : ""; const s = txt(".ch .end .pill, .ch .end .badge, .ch .end .p71-st") || "Off"; return [tone(s), cap(s), `Dictate ${key}`]; }
      case "Containers": { const td = $$("tbody td", c).map((x) => x.textContent.trim()); return [tone(td[2] || ""), cap(td[2] || "—"), `app ${td[3] || ""} · up ${td[4] || ""}`]; }
      case "Workers": { const rows = $$(".wlist > li .wrow", c); const def = rows.find((r) => $("input[type=radio]:checked", r)); const s = def ? ($(".wsdot", def) || $(".p71-st", def))?.textContent.trim() || "" : ""; return [tone(s), cap(s || "—"), `${rows.length} worker${rows.length === 1 ? "" : "s"} · default ${def ? $(".wname b", def).textContent : "—"}`]; }
      case "This Mac's worker":
      case "This machine's worker":
      case "Worker": { const s = txt(".ch .end .pill") || (txt(".ch .end .p71-sub") ? "model unloaded" : txt(".ch .end .p71-st")); const m = txt(".pill.model"); return [/unloaded|idle/i.test(s) ? "ok" : tone(s), /unloaded|idle/i.test(s) ? "Ready" : cap(s.split("·")[0]), `${m.split("·")[0].trim()} · ${/unloaded|idle/i.test(s) ? "unloaded" : "loaded"}`]; }
      case "Dictionary": { const n = $$("li", c).length; return ["off", `${n} terms`, txt(".ch .note") || "names and words"]; }
      case "Text model": { const s = txt(".ch .end .badge, .ch .end .pill, .ch .end span"); return [tone(s), cap(s || "—"), txt(".tmseg [aria-pressed=true], .tmseg [aria-selected=true]") || txt(".ch .note")]; }
      case "Clean up": return ["off", "", "from a recording's Clean up tab"];
      case "Document generation": { const keyed = $$(".kst.on", c).length; return [keyed ? "ok" : "off", keyed ? `${keyed} keyed` : "No keys", `${$$(".prov > li .prow", c).length} providers`]; }
      case "Document prompts": { const rows = $$(".p71-sum", c); return ["off", rows.length ? (rows.every((r) => /default/.test(r.textContent)) ? "Default" : "Edited") : cap(txt(".pstate") || "default"), "Requirements · Translation"]; }
      case "Models": { const inst = $$(".mlist > li", c).filter((li) => /installed/i.test(li.textContent)).length; const pick = (i) => $$(".mdef", c)[i]?.querySelector("input:checked")?.parentElement?.textContent.trim() || "—"; return [inst ? "ok" : "warn", inst ? `${inst} installed` : "None installed", `final ${pick(0)} · live ${pick(1)}`]; }
      case "Voices · text-to-speech": { const inst = (c.textContent.match(/(?<!un|not )installed/gi) || []).length; return [inst ? "ok" : "off", inst ? `${inst} installed` : "None installed", "Paradee · Supertonic 3"]; }
      case "Retention": { const a = $("#set-audio_retention_days", c)?.value; const t2 = $("#set-transcript_retention_days", c)?.value; return ["off", "", `audio ${a || "?"} d · transcripts ${t2 || "never"} d`]; }
      case "Transcription defaults": { const q = $("[aria-labelledby=set-quiet-l] [aria-pressed=true]", c)?.textContent || ""; const l = $("[aria-labelledby=set-lat-l] [aria-pressed=true]", c)?.textContent || ""; return ["off", "", `quiet ${q} · live ${l}`.toLowerCase()]; }
      case "Access password": { const on = /\bOn\b/.test(txt(".ch .end")); return [on ? "ok" : "off", on ? "On" : "Off", "console + API on the network"]; }
      case "Settings": { const a = $("#set-audio_retention_days", c)?.value; return ["off", "", `audio ${a || "?"} days · password ${/Off/.test(txt(".access")) ? "off" : "on"}`]; }
      case "API keys": return ["off", txt(".ch .note") || "", `/v1 key ${$$(".ak-req .lswitch", c)[0]?.getAttribute("aria-checked") === "true" ? "required" : "not required"}`];
      case "Home Assistant (Wyoming)": { const s = txt(".ch .end .pill, .ch .end span"); return [tone(s), cap(s || "Off"), /No listeners/.test(c.textContent) ? "no listeners yet" : `${$$("tbody tr, .ha-l", c).length} listeners`]; }
      case "LM Studio proxy": { const s = txt(".ch .end .pill, .ch .end span"); return [tone(s), cap(s || "Off"), "port 10320"]; }
      default: return ["off", "", txt(".ch .note")];
    }
  }
  const stChip = ([t, w]) => (w ? `<span class="p71b-st ${t}">${w}</span>` : "");

  // ---- C: the "On this tab:" jump row (owner's 71-1 = C), now marking the section in view
  function jump() {
    const bar = $(".sttabs")?.parentElement;
    if (!bar || $(".p71b-jump", bar)) return;
    const cs = cards();
    if (cs.length < 2) return;
    bar.appendChild(el(`<nav class="p71b-jump" aria-label="On this tab"><span class="l">On this tab:</span>${cs.map((c, i) => `<a href="#" class="${i === 0 ? "on" : ""}" ${i === 0 ? 'aria-current="true"' : ""}>${short(title(c))}</a>`).join("")}</nav>`));
  }

  if (V === "d") {
    // overview + detail (no long stack): tiles on the left, the selected section only on the right
    const cs = cards();
    const groups = [];
    let cur = { name: "", items: [] };
    for (const node of [...panel.querySelectorAll(".syssec, section.card")]) {
      if (node.classList.contains("syssec")) { if (cur.items.length) groups.push(cur); cur = { name: node.textContent.trim(), items: [] }; }
      else if (cs.includes(node)) cur.items.push(node);
    }
    if (cur.items.length) groups.push(cur);
    const sels = [].concat(o.sel || []);
    const sel = sels.map((t) => cs.find((c) => title(c) === t)).find(Boolean) || cs[0];
    const wrap = el(`<div class="p71d"><nav class="p71d-nav" aria-label="Sections on this tab"></nav><div class="p71d-main"></div></div>`);
    const nav = $(".p71d-nav", wrap), main = $(".p71d-main", wrap);
    for (const g of groups) {
      if (g.name && groups.length > 1) nav.appendChild(el(`<div class="p71d-g">${g.name}</div>`));
      for (const c of g.items) {
        const s = summary(c);
        nav.appendChild(el(`<button type="button" class="p71d-t" ${c === sel ? 'aria-current="true"' : ""}><b>${short(title(c))}${stChip(s)}</b><small>${s[2] || "&nbsp;"}</small></button>`));
      }
    }
    $$(".syssec", panel).forEach((h) => (h.style.display = "none"));
    panel.appendChild(wrap);
    for (const c of cs) { if (c === sel) { main.appendChild(c); c.style.gridColumn = "auto"; } else c.style.display = "none"; }
    $$(".stsec", panel).forEach((s) => { if (!s.querySelector("section.card:not([style*='display: none'])")) s.style.display = "none"; });
  } else {
    jump();
    if (V === "c" || V === "ac") {
      document.documentElement.classList.add("p71bc");
      for (const c of cards()) {
        const ch = $(":scope > .ch, :scope > form > .ch", c);
        const hid = $$(".hint:not(.ak-empty), .mnote, .whint, .tmnote, .ak-lead, .ak-note, .foot, .tts-g > p, .dfoot", c).map((x) => x.textContent.trim()).filter(Boolean);
        if (ch && hid.length) { const b = el(`<button type="button" class="p71b-i" aria-label="About ${title(c)}">i</button>`); b.title = hid.join("\n\n").slice(0, 600); const end = $(".end", ch); end ? end.prepend(b) : ch.appendChild(b); }
      }
    }
    if (V === "a" || V === "ac") {
      if (!phone) {
        const cs = cards();
        $$(".syssec", panel).forEach((h) => (h.style.display = "none"));
        const cols = el(`<div class="p71b-cols"><div></div><div></div></div>`);
        panel.appendChild(cols);
        const [c1, c2] = cols.children;
        for (const c of cs) { c.style.gridColumn = "auto"; const tgt = c1.offsetHeight <= c2.offsetHeight ? c1 : c2; tgt.appendChild(c); }
        $$(".stsec", panel).forEach((s) => (s.style.display = "none"));
      }
    }
    if (V === "b") {
      cards().forEach((c, i) => {
        const ch = $(":scope > .ch, :scope > form > .ch", c);
        if (!ch) return;
        const s = summary(c);
        if (i > 0) {
          c.classList.add("p71b-fold");
          [...c.children].forEach((k) => { if (k !== ch && !(k.tagName === "FORM" && k.contains(ch))) k.style.display = "none"; });
          if (ch.parentElement.tagName === "FORM") [...ch.parentElement.children].forEach((k) => { if (k !== ch) k.style.display = "none"; });
          $$(":scope > .note, :scope > .end", ch).forEach((k) => (k.style.display = "none"));
          ch.appendChild(el(`<span style="display:inline-flex;gap:10px;align-items:center;min-width:0">${stChip(s)}<span class="p71b-sum">${s[2] || ""}</span></span>`));
          ch.appendChild(el(`<button type="button" class="p71b-chev" aria-expanded="false" aria-label="Open ${title(c)}">▸</button>`));
        } else {
          ch.appendChild(el(`<button type="button" class="p71b-chev" aria-expanded="true" aria-label="Close ${title(c)}" style="margin-left:8px">▾</button>`));
        }
      });
    }
  }
  // change 2 on d: the crumb names the open tab and section
  if (o.crumb && V === "d") {
    const cr = $(".top .crumb"), sl = $(".p71d-t[aria-current=true] b");
    const TL = { machine: "Machines & models", dictionary: "Dictionary", text: "Text & documents", storage: "Storage & access", connections: "Connections" };
    if (cr && sl) cr.textContent = `/ ${TL[o.tab] || ""} · ${sl.childNodes[0].textContent.trim()}`;
  }
  window.__S52_APPLIED = true;
})();
