/**
 * Change 58e (proposed) — System → Wording, Text model card: the "Unload Whisper while cleaning up" switch becomes the
 * shared GPU sharing control (docs/plans/GPU-SHARING-PLAN.md §3, §6.1): Off · Smart · Always swap, the memory-domain line,
 * "Models we may unload" (dropdown of LM Studio models, empty by default), "Loaded in LM Studio now" + Unload /
 * Force unload (reused from approved 56d4) and a compact "Recent GPU swaps" list (#56i wording).
 * Review only: injected on the real page by tools/p58-review.cjs, not imported by the app.
 *
 *   window.__S52 = { state: 'migrated' | 'smart' | 'force' | 'other' | 'laptop8' | 'unknown' }
 *   migrated = the value the one-time migration gives the LIVE switch (checked → Always swap, unchecked → Off).
 *
 * Reuses shipped classes: .p44tick (slot) .seg (aria-pressed) .sel .chip .btn.sm(.ghost.danger/.dangerfill) .confirm .cbtns .link .mono
 * New CSS is scoped to .p58gpu. Sample data: sizes, free memory, swaps and the laptop rows are [sample].
 */
(function () {
  const o = window.__S52 || {};
  const st = o.state || "migrated";
  const S = "[sample]";
  const card = document.getElementById("tmcard");
  const tick = card && (card.querySelector(".p44tick") || card.querySelector("#p58-gpu"));
  if (!tick) { window.__S52_APPLIED = true; return; }
  const was = tick.querySelector("input") ? tick.querySelector("input").checked : false;
  const css = `
.tmodel .p58gpu{display:flex;flex-direction:column;gap:7px}
.tmodel .p58gpu .p58h{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.tmodel .p58gpu .p58l{font-size:12.5px;font-weight:600;color:var(--text);min-width:120px}
.tmodel .p58gpu .seg button{height:28px;padding:0 12px;font-size:12.5px}
.tmodel .p58gpu .seg.p58dis{opacity:.5}
.tmodel .p58gpu .p58in{margin-left:132px;display:flex;flex-direction:column;gap:7px;min-width:0}
.tmodel .p58gpu .p58gh{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:2px;font-size:11.5px;color:var(--muted)}
.tmodel .p58gpu .p58gh b{color:var(--text-2);font-weight:600;margin-right:4px}
.tmodel .p58gpu .p58gh li.on,.tmodel .p58gpu .p58gh li.on b{color:var(--text)}
.tmodel .p58gpu .p58row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12.5px;color:var(--text-2)}
.tmodel .p58gpu .p58row b{color:var(--text);font-weight:600}
.tmodel .p58gpu .lab{font-size:11.5px;font-weight:600;color:var(--muted)}
.tmodel .p58gpu .p58dot{width:7px;height:7px;border-radius:50%;background:var(--green);display:inline-block;margin-right:7px;vertical-align:1px}
.tmodel .p58gpu .p58dot.n{background:var(--faint)}
.tmodel .p58gpu .p58mig{font-size:11.5px;color:var(--muted)}
.tmodel .p58gpu .sel{height:30px;max-width:260px}
.tmodel .p58gpu .p56-ans{color:var(--amber);font-weight:600}
.tmodel .p58gpu .p58sw{margin:0;padding:0;list-style:none;font-size:12px;color:var(--text-2);display:flex;flex-direction:column;gap:2px}
.tmodel .p58gpu .p58sw .mono{color:var(--muted);margin-right:6px}
.tmodel .p58gpu .p58tip{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:var(--r-ctl);background:var(--primary-soft);font-size:12px;color:var(--text-2)}
.tmodel .p58gpu .p58tip svg{width:14px;height:14px;flex:none;color:var(--primary)}
.tmodel .p58gpu .confirm{margin:0}
.tmodel .p58gpu button.link{background:none;border:0;padding:6px 2px;min-height:32px;font-size:12.5px;cursor:pointer}
.tmodel .p58gpu .p58fh{font-size:11.5px;color:var(--muted)}
@media (max-width:700px){
  .tmodel .p58gpu .p58l{min-width:0;flex-basis:100%}
  .tmodel .p58gpu .seg{width:100%} .tmodel .p58gpu .seg button{flex:1;height:40px}
  .tmodel .p58gpu .p58in{margin-left:0}
  .tmodel .p58gpu .sel{max-width:none;width:100%;height:40px}
  .tmodel .p58gpu .p58row .btn{height:40px;flex:1}
}`;
  let el = document.getElementById("p58e-css");
  if (!el) { el = document.createElement("style"); el.id = "p58e-css"; document.head.appendChild(el); }
  el.textContent = css;

  const shown = (card.querySelector(".pkf .pid") || card.querySelector(".pkf") || {}).textContent || "";
  const laptop = st === "laptop8";
  const id = laptop ? "qwen3.8-4b" : (shown.match(/[\w.\-/]+/) || ["the text model"])[0];
  const size = laptop ? "3.4 GB" : "15.6 GB";
  const pol = st === "migrated" ? (was ? 2 : 0) : 1;
  const names = ["Off", "Smart", "Always swap"];
  const btn = (t, cls = "", extra = "") => `<button type="button" class="btn sm ${cls}" ${extra}>${t}</button>`;
  const info = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 11v5.2M12 7.6v.2" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>';
  const force = st === "force";
  const other = st === "other";
  const seg = `<div class="seg${other ? " p58dis" : ""}" role="group" aria-labelledby="p58-gl">${names.map((n, i) => `<button type="button" aria-pressed="${i === pol}"${other ? " disabled" : ""}>${n}</button>`).join("")}</div>`;
  const hints = [
    ["Smart", "Frees Whisper only when the text model doesn't fit next to it; the next transcription reloads it (about 4 s)."],
    ["Always swap", "Frees Whisper before every clean-up."],
    ["Off", "Never frees anything."],
  ];
  const hintList = `<ul class="p58gh">${hints.map(([n, t]) => `<li class="${names[pol] === n ? "on" : ""}"><b>${n}</b>${t}</li>`).join("")}</ul>`;
  const mig = st === "migrated" ? `<span class="p58mig">Set to ${names[pol]} from your old “Unload Whisper while cleaning up” switch (it was ${was ? "on" : "off"}). New installs start on Smart.</span>` : "";
  const domain = other
    ? `<div class="p58row"><span><span class="p58dot n" aria-hidden="true"></span>Whisper runs on <b>gpu-laptop</b> and LM Studio on <b>this Mac</b> — different machines, nothing to share. ${S}</span><button type="button" class="link">Change</button></div>`
    : st === "unknown"
      ? `<div class="p58row"><span><span class="p58dot n" aria-hidden="true"></span>Shares memory with LM Studio on this machine · <b>free memory unknown</b> — Smart frees only Whisper. ${S}</span><button type="button" class="link">Change</button></div>`
      : `<div class="p58row"><span><span class="p58dot" aria-hidden="true"></span>Shares memory with LM Studio on ${laptop ? "<b>gpu-laptop</b> · 2.1 of 8 GB free" : "<b>this machine</b> · 31 of 48 GB free"} ${S}</span><button type="button" class="link">Change</button></div>`;
  const confirm = force ? `<div class="confirm" role="alertdialog" aria-labelledby="p58-cf"><p id="p58-cf"><b>LM Studio is answering with ${id} — force unload?</b> The reply in progress will stop.</p>
      <div class="cbtns">${btn("Cancel", "", "autofocus")}<button type="button" class="btn sm dangerfill">Force unload</button></div></div>` : "";
  const body = other ? "" : `
      <div class="p58row"><span class="lab">Models we may unload</span>
        <select class="sel" aria-label="Models we may unload"><option>None — only models this app loaded</option><option>${id}</option><option>nvidia-nemotron-3.5-bolt-e4b</option></select></div>
      <div class="p58row"><span class="lab">Loaded in LM Studio now ${S}</span>
        <span><b class="mono">${id}</b> · ${size}${force ? ' · <span class="p56-ans">answering</span>' : ""}</span>${btn("Unload")}${btn("Force unload", "ghost danger", force ? 'aria-expanded="true"' : "")}</div>
      ${confirm}
      <div><span class="lab">Recent GPU swaps ${S}</span><ul class="p58sw">
        <li><span class="mono">14:02</span>dictation · ${laptop ? "freed Whisper Large-v3 · 3.1 GB · 0.6 s" : "fit — nothing freed"}</li>
        <li><span class="mono">13:58</span>clean-up · ${laptop ? "freed Whisper Large-v3 · 3.1 GB · 0.7 s" : "fit — nothing freed"}</li>
        <li><span class="mono">13:40</span>clean-up · kept: LM Studio was answering</li></ul></div>
      ${laptop ? `<div class="p58tip">${info}<span>A 2B text model (e.g. qwen3.5-2b) fits next to Whisper on this 8 GB card, so dictation doesn't swap on every take.</span></div>` : ""}`;
  const blk = document.createElement("div");
  blk.className = "p44tick p58gpu";
  blk.id = "p58-gpu";
  blk.innerHTML = `
    <div class="p58h"><span class="p58l" id="p58-gl">GPU sharing</span>${seg}</div>
    <div class="p58in">${other ? "" : hintList}${mig}${domain}${body}
      <span class="p58fh">One setting for clean-ups, dictation and Home Assistant. Smart never unloads a model LM Studio is answering with; Force unload is the manual override.</span></div>`;
  tick.replaceWith(blk);
  window.__S52_APPLIED = true;
})();
