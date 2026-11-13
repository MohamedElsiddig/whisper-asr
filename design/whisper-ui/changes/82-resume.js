/**
 * #82 Resume a recording into the same note (A61, P9 stage S8) — DESIGN PROTOTYPE, injected after changes/79-notes.js
 * (the approved 79-2 A note page) for review captures. Not production code (see mockups/p82-resume-recording-spec.md).
 *
 * window.__S82 = { base: [chg, …] (drawn on both sides), bstate (state for the base items), chg, state }
 *   "rec"     82-1  "Record more" in the note bar
 *   "target"  82-2  Transcribe: "Goes into note · Thursday standup · part 2" strip
 *   "partsA"  82-3 A  parts row under the note bar, one recording at a time (recommended)   state: running | part2
 *   "partsB"  82-3 B  one merged transcript with part dividers
 *   "sum"     82-4  one AI summary for the whole note, cites "P2 03:10"                       state: stale | removed
 *   "edge"    82-5  part ⋯ menu + edge states                                                 state: remove | audiodel | deleted | running
 *   "list"    82-6  Notes list / preview / History show the parts                             state: history
 *   "spk"     82-7  speakers across parts (part 2 transcript)
 *   "cons"    82-8  consent line when continuing into a note
 *   "marks"   82-9  Your notes: marks grouped per part
 * Every name, time, text and file name is [sample]. New classes are prefixed p82-.
 */
(function () {
  const S = window.__S82 || {};
  const $ = (q, r = document) => r.querySelector(q);
  const $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;
  const notesI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 16h5"/></svg>`;
  const infoI = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>`;
  const dot = `<span class="rdot" aria-hidden="true"></span>`;
  const pt = (p, s) => `<a class="p79-t p82-pt" href="#" title="Play part ${p} from ${s}">P${p} ${s}</a>`;
  const P2T = ["Okay, we're back — Lina joined us for the pricing part.", "Lina, can you hold the price until the end of the month?", "If you can, we confirm 400 units by Friday.", "Yes, I can hold it until the end of the month.", "Great — please send the order form today."];
  const PARTS = [
    { n: 1, d: "11 Nov 04:15", len: "18:04", f: "standup.m4a" },
    { n: 2, d: "11 Nov 09:30", len: "06:12", f: "Recording 11 Nov 09-30.webm" },
  ];

  const CSS = `
  .p82-parts { display: flex; align-items: center; gap: 8px; padding: 8px 13px; border-bottom: 1px solid var(--border); flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
  .p82-parts .lab { font: 600 10.5px var(--sans); text-transform: uppercase; letter-spacing: .06em; color: var(--faint); flex: none; }
  .p82-parts .tot { font-size: 12px; color: var(--muted); flex: none; margin-right: 4px; }
  .p82-part { display: inline-flex; align-items: center; gap: 7px; height: 32px; padding: 0 6px 0 10px; border: 1px solid var(--border-strong); border-radius: var(--r-ctl); background: var(--surface); font-size: 12.5px; font-weight: 600; color: var(--text); white-space: nowrap; flex: none; cursor: pointer; }
  .p82-part .n { display: inline-grid; place-items: center; min-width: 18px; height: 18px; border-radius: 5px; background: var(--inset); font: 700 11px var(--sans); color: var(--text-2); }
  .p82-part .d { font: 500 11.5px var(--mono); color: var(--muted); font-feature-settings: normal; }
  .p82-part button { border: 0; background: none; font: inherit; color: inherit; padding: 0; height: 100%; display: inline-flex; align-items: center; gap: 7px; cursor: pointer; }
  .p82-part .m { display: inline-grid; place-items: center; width: 24px; height: 24px; border-radius: 6px; color: var(--muted); }
  .p82-part .m .i { width: 14px; height: 14px; }
  .p82-part[aria-current=true] { border-color: var(--primary); background: var(--primary-soft); color: var(--primary); box-shadow: inset 0 0 0 1px var(--primary); }
  .p82-part[aria-current=true] .n { background: var(--primary); color: #fff; }
  .p82-part.live { border-color: color-mix(in srgb, var(--red) 45%, var(--border)); }
  .p82-part.live .rdot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); display: inline-block; }
  .p82-part.gone .d { text-decoration: line-through; }
  .p82-recbtn .rdot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); display: inline-block; }
  .p82-tgt { display: inline-flex; max-width: 100%; text-align: left; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0 0 12px; padding: 9px 12px; border-radius: var(--r-ctl); border: 1px solid var(--primary-soft-border); background: var(--primary-soft); font-size: 13px; color: var(--text); }
  .p82-tgt .i { width: 15px; height: 15px; color: var(--primary); flex: none; }
  .p82-tgt b { font-weight: 650; }
  .p82-tgt .tx { flex: 1 1 0; min-width: 0; }
  .p82-tgt .end { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  ol.segs > li.p82-div { grid-template-columns: none; max-width: none; background: none; border: 0; padding: 0; }
  .p82-div { list-style: none; display: flex !important; align-items: center; gap: 10px; margin: 18px 0 10px; font-size: 12px; color: var(--muted); }
  .p82-div::before, .p82-div::after { content: ""; flex: 1; border-top: 1px dashed var(--border-strong); }
  .p82-div b { color: var(--text); font-weight: 650; }
  .p82-hint { margin: 10px 0; }
  .p82-marks h5 { margin: 10px 0 4px; font: 600 11.5px var(--sans); color: var(--text-2); }
  .p82-menu { position: absolute; z-index: 40; min-width: 270px; }
  .p82-new { outline: 2px solid var(--primary); outline-offset: 2px; border-radius: 6px; }
  @media (max-width: 700px) { .p82-parts .lab { display: none; } .p82-part { height: 44px; } .p82-part .dt { display: none; } .p82-part .m { width: 36px; height: 36px; } .p82-tgt .end { margin-left: 0; } }
  `;

  // ------------------------------------------------------------ 82-1 Record more
  function rec() {
    const end = $(".p79-nbar .end");
    if (!end || $(".p82-recbtn")) return;
    end.insertAdjacentHTML("afterbegin", `<a class="btn sm p82-recbtn" href="#/transcribe?note=sample" title="Record or upload the next part of this note">${dot}Record more</a>`);
  }

  // ------------------------------------------------------------ 82-3 parts row
  const partBtn = (p, o = {}) => `<span class="p82-part${o.live ? " live" : ""}" ${o.cur ? 'aria-current="true"' : ""}><button type="button" class="pb" ${o.cur ? 'aria-current="true"' : ""} aria-label="Part ${p.n}${o.live ? ", " + o.live : `, ${p.d}, ${p.len}`}">
      <span class="n">${p.n}</span>${o.live ? `${dot}<span>${o.live}</span>` : `<span class="dt">${p.d}</span><span class="d">${p.len}</span>`}${o.chip || ""}</button><button type="button" class="m" aria-label="Part ${p.n} actions" title="Part actions">${ic("more")}</button></span>`;
  function partsRow(o = {}) {
    if ($(".p82-parts")) return;
    const nb = $(".p79-nbar");
    if (!nb) return;
    const cur = o.cur || 1;
    const btns = (o.parts || PARTS).map((p) => partBtn(p, { cur: p.n === cur, ...(o.opt && o.opt[p.n]) })).join("");
    nb.insertAdjacentHTML("afterend", `<div class="p82-parts" role="group" aria-label="Parts of this note"><span class="lab">Parts</span><span class="tot">${o.tot || "2 · 24:16"}</span>${btns}${o.extra || ""}</div>`);
    // the open part (or the one recording now) is scrolled into view on narrow screens
    const row = $(".p82-parts"), tg = $(".p82-part.live", row) || $(".p82-part:has(.run)", row) || $(".p82-part[aria-current=true]", row);
    if (tg && tg.offsetLeft + tg.offsetWidth > row.clientWidth) row.scrollLeft = tg.offsetLeft - 40;
  }
  function partsA(state) {
    if (state === "running") return partsRow({ tot: "3 · 24:16 so far", parts: [...PARTS, { n: 3, d: "", len: "" }], opt: { 3: { live: "Recording · 04:12" } } });
    if (state === "transcribing") return partsRow({ tot: "3 · 28:28", parts: [...PARTS, { n: 3, d: "11 Nov 10:05", len: "04:12" }], opt: { 3: { chip: `<span class="p79-chip run">Transcribing 40%</span>` } } });
    if (state === "part2") return part2();
    partsRow();
  }
  // part 2 selected: the job header + player are part 2's (sample)
  function part2(extraHint) {
    partsRow({ cur: 2 });
    const fn = $("section.card.job .ch.jh .fn");
    if (fn) fn.textContent = PARTS[1].f;
    const pt2 = $$("section.card.job .player .ptime");
    if (pt2[1]) pt2[1].textContent = "6:12";
    const T = P2T, names = ["Sara", "Sara", "You", "Speaker 3", "Sara"];
    const lis = $$("ol.segs > li");
    lis.slice(0, 5).forEach((li, i) => {
      const p = $(":scope > p", li); if (p) p.textContent = T[i];
      const ts = $(":scope > .ts", li); if (ts) ts.textContent = ["00:00", "00:06", "00:11", "00:15", "00:21"][i];
      const bn = $(".p78-bn", li); if (bn) bn.textContent = names[i];
    });
    lis.slice(5).forEach((li) => li.remove());
    const w = document.createTreeWalker($("section.card.job"), NodeFilter.SHOW_TEXT);
    for (let n; (n = w.nextNode());) if (n.nodeValue.includes("18:04.2")) n.nodeValue = n.nodeValue.replace("18:04.2", "6:12.4");
    if (extraHint) extraHint();
  }

  // ------------------------------------------------------------ 82-3 B merged transcript
  function partsB() {
    const ol = $("ol.segs");
    if (!ol) return;
    const lis = $$(":scope > li", ol);
    lis.slice(3).forEach((li) => li.remove());
    ol.insertAdjacentHTML("afterbegin", `<li class="p82-div"><b>Part 1</b>11 Nov 04:15 · 18:04 · standup.m4a</li>`);
    ol.insertAdjacentHTML("beforeend", `<li class="p82-div"><b>Part 2</b>11 Nov 09:30 · 06:12 · Recording 11 Nov 09-30.webm</li>`);
    const T = [["Sara", P2T[0], "18:04"], ["You", P2T[2], "18:15"], ["Speaker 3", P2T[3], "18:19"]];
    T.forEach(([n, x, t], i) => {
      const src = [lis[0], lis[2], lis[3]][i];
      const c = src.cloneNode(true);
      const p = $(":scope > p", c); if (p) p.textContent = x;
      const ts = $(":scope > .ts", c); if (ts) ts.textContent = t;
      const bn = $(".p78-bn", c); if (bn) bn.textContent = n;
      c.classList.remove("p78-cont");
      ol.appendChild(c);
    });
    const pt = $$("section.card.job .player .ptime");
    if (pt[1]) pt[1].textContent = "24:16";
    const small = $("section.card.job .ch.jh .fn");
    if (small) small.textContent = "Thursday standup · 2 parts";
  }

  // ------------------------------------------------------------ 82-4 summary across parts
  function sum(state) {
    const meta = $(".p79-sum .meta");
    if (meta) meta.textContent = "sample-7b-instruct · local · 11 Nov 09:41 · from your notes, 3 marks and 2 parts (24 min)";
    // cites name the part when the note has more than one
    const map = { "00:09": [1, "00:09"], "00:16": [1, "00:16"], "00:27": [1, "00:27"], "00:03": [1, "00:03"] };
    $$(".p79-sum .p79-t").forEach((a) => { const m = map[a.textContent.trim()]; if (m) a.outerHTML = pt(m[0], m[1]); });
    const out = $$(".p79-sum .p79-sec").find((s) => /Major outcomes/.test(s.textContent));
    if (out) $("ul", out).insertAdjacentHTML("beforeend", `<li class="p82-new">Lina holds the price until the end of the month if 400 units are confirmed by Friday ${state === "removed" ? `<span class="p79-chip" title="This part was removed from the note">part removed</span>` : pt(2, "00:15")}</li>`);
    const nx = $$(".p79-sum .p79-sec").find((s) => /Immediate next steps/.test(s.textContent));
    if (nx) $("ul", nx).insertAdjacentHTML("beforeend", `<li class="p82-new"><span class="p79-chip who">You</span> Confirm the 400 units by Friday ${state === "removed" ? `<span class="p79-chip">part removed</span>` : pt(2, "00:11")}</li>`);
    if (state === "stale" || state === "removed") {
      const head = $(".p79-sum .p79-sh");
      const why = state === "stale" ? "Part 2 was added at 09:36 — this summary covers part 1 only." : "Part 2 was removed from this note — the summary still mentions it.";
      if (head) head.insertAdjacentHTML("afterend", `<div class="p79-strip amb">${ic("alert")}<span><b>Out of date</b> — ${why}</span><span class="end"><button class="btn sm primary">${ic("restart")}Regenerate</button></span></div>`);
      if (state === "stale") { $$(".p82-new").forEach((e) => e.remove()); if (meta) meta.textContent = "sample-7b-instruct · local · 11 Nov 04:40 · from your notes, 2 marks and part 1 (18 min)"; }
    }
  }

  // ------------------------------------------------------------ 82-5 part menu + edge states
  function edge(state) {
    if (state === "running") return partsA("running");
    if (state === "transcribing") return partsA("transcribing");
    if (state === "audiodel") return partsRow({ opt: { 1: { chip: `<span class="p79-chip">audio deleted</span>` } } });
    if (state === "deleted") {
      partsRow({ tot: "1 · 06:12", parts: [{ ...PARTS[1], n: 1 }] });
      const fn = $("section.card.job .ch.jh .fn"); if (fn) fn.textContent = PARTS[1].f;
      const pr = $(".p82-parts");
      pr.insertAdjacentHTML("beforeend", `<span class="p79-sub" style="flex:none">· a part was deleted 12 Nov (its recording was deleted in History)</span>`);
      return;
    }
    partsRow();
    const b = $$(".p82-part")[0];
    const r = b.getBoundingClientRect();
    if (state === "remove") {
      document.body.insertAdjacentHTML("beforeend", `<div class="li-back"></div><div class="li-dlg" role="alertdialog" aria-modal="true" aria-labelledby="p82-rm"><div class="lh"><h3 id="p82-rm">Remove part 1 from this note?</h3></div><div class="lb" style="display:grid;gap:10px"><p style="margin:0">The recording <b>standup.m4a</b> stays in History, without a note. Your notes stay here; the AI summary is marked out of date.</p></div><div class="lf"><span style="flex:1"></span><button class="btn">Cancel</button><button class="btn primary">Remove from note</button></div></div>`);
      return;
    }
    document.body.insertAdjacentHTML("beforeend", `<div class="p79-menu p82-menu" role="menu" aria-label="Part 1 actions" style="left:${Math.min(r.left + scrollX, innerWidth - 290)}px;top:${r.bottom + scrollY + 4}px">
      <button role="menuitem">${ic("play")}Open part 1</button><button role="menuitem">${ic("hist")}Show in History</button><hr>
      <button role="menuitem">${notesI}Remove from this note…</button><button role="menuitem" class="red">${ic("x")}Delete recording…</button></div>`);
  }

  // ------------------------------------------------------------ 82-2 Transcribe target + 82-8 consent line
  function target() {
    const row = $("main .card.newcard .dz .acts-r");
    if (!row || $(".p82-tgt")) return;
    row.insertAdjacentHTML("beforebegin", `<div class="p82-tgt" role="status">${notesI}<span class="tx">Goes into note <b>Thursday standup</b> as part 2<span class="p79-sub" style="display:block">the next recording, upload or link only</span></span><span class="end"><a class="btn sm ghost" href="#">${ic("x")}Don't add</a></span></div>`);
  }
  function cons() {
    const l = $(".p79-consline");
    if (l) l.innerHTML = `${ic("alert")}Recording others again? Tell everyone, including anyone who joined since.`;
  }

  // ------------------------------------------------------------ 82-6 Notes list / History
  function list(state) {
    if (state === "history") {
      const a = $$(".p79-nlink").find((x) => /Thursday standup/.test(x.textContent));
      if (a) a.insertAdjacentHTML("beforeend", ` · part 1 of 2`);
      return;
    }
    const row = $$(".p79-li").find((x) => /Thursday standup/.test(x.textContent));
    if (row) { const c = $$(".p79-chip", row).find((x) => /18:04/.test(x.textContent)); if (c) c.lastChild.textContent = "24:16 · 2 parts"; }
    const pv = $(".p79-prev");
    if (pv) { const c = $$(".p79-chip", pv).find((x) => /18:04/.test(x.textContent)); if (c) c.lastChild.textContent = "2 parts · 24:16 · Sara, You, Omar, Speaker 3"; }
  }

  // ------------------------------------------------------------ 82-7 speakers across parts
  function spk() {
    part2(() => {
      const pl = $("section.card.job .player");
      if (pl) pl.insertAdjacentHTML("afterend", `<div class="p79-strip info p82-hint">${infoI}<span>Speakers are found in each part on its own. <b>Sara</b> was named from her remembered voice; <b>Speaker 3</b> is new in this part — name it here.</span><span class="end"><a class="btn sm" href="#">How this works</a></span></div>`);
    });
  }

  // ------------------------------------------------------------ 82-9 marks per part
  function marks() {
    const m = $(".p79-marks");
    if (!m) return;
    m.innerHTML = `<h4>Marks from the recordings</h4><h5>Part 1 · 11 Nov 04:15</h5><div>${pt(1, "00:16")} retention</div><div>${pt(1, "00:27")} worker stable on the GPU</div><h5>Part 2 · 11 Nov 09:30</h5><div>${pt(2, "00:11")} 400 units by Friday</div>`;
  }

  function apply(c, st) {
    switch (c) {
      case "rec": return rec();
      case "target": return target();
      case "partsA": return partsA(st);
      case "partsB": return partsB();
      case "sum": return sum(st);
      case "edge": return edge(st);
      case "list": return list(st);
      case "spk": return spk();
      case "cons": return cons();
      case "marks": return marks();
    }
  }
  try {
    if (!$("#p82-css")) { const st = document.createElement("style"); st.id = "p82-css"; st.textContent = CSS; document.head.appendChild(st); }
    for (const b of S.base || []) apply(b, b === S.chg ? S.state : S.bstate);
    if (S.chg) apply(S.chg, S.state);
  } catch (e) { console.log("p82 error", e && e.message); }
  window.__S82_APPLIED = true;
})();
