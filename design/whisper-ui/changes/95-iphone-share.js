/**
 * #95 iPhone share — design prototype (injected into the UI preview for review captures only; never shipped).
 * System → Storage & access → API keys: a third header button "iPhone share" opens an inline panel in the existing
 * Pair panel pattern (.akp), with numbered steps; the finished setup is one more row in the existing key list.
 * window.__S52.state:
 *   p-open    panel open, HTTPS on: 1 certificate · 2 copy setup code · 3 add the shortcut · 4 share a file
 *   p-copied  … after "Copy setup code": the code is shown once, step 2 done, header button becomes Done
 *   p-http    … plain http (make tls never ran): step 1 is the amber "no certificate" line, no download
 *   p-set     panel closed; the key "iPhone share" in the list (phone glyph, Upload only chip, Edit + Revoke, no Rotate)
 *   p-revoke  … its Revoke confirm (existing confirm box, new sentence)
 * Only existing classes (card .ch .end, btn sm/primary/ghost/danger, akp*, ak-row*, ak-scope, ak-secret, ak-once,
 * confirm ak-conf, cbtns, dangerfill) plus .p95-* for the step list. Every value is [sample]; the key is a fake.
 */
(() => {
  const S = (window.__S52 || {}).state || "";
  const done = () => { window.__S52_APPLIED = true; };
  const card = document.getElementById("api-keys");
  if (!card) return done();
  const ADDR = "https://app.local";
  const CODE = `${ADDR}|wa_upl_EXAMPLE9f3kQ7mZ2xLr`;
  const ic = (n) => `<svg class="i" aria-hidden="true" focusable="false"><use href="#i-${n}"></use></svg>`;

  // New icon: a phone (the sprite has a desktop "device" only). 24 grid, same stroke as the sprite.
  const dev = document.getElementById("i-device");
  if (dev && !document.getElementById("i-phone")) dev.insertAdjacentHTML("afterend", '<symbol id="i-phone" viewBox="0 0 24 24"><rect x="6.5" y="2.5" width="11" height="19" rx="2.5"></rect><path d="M10.5 18.5h3"></path></symbol>');

  document.head.insertAdjacentHTML("beforeend", `<style>
.p95-steps{list-style:none;margin:10px 0 0;padding:0;display:flex;flex-direction:column;gap:8px;max-width:880px}
.p95-steps li{display:flex;gap:12px;align-items:flex-start;padding:10px 12px;background:var(--surface);border:1px solid var(--border);border-radius:var(--r-ctl)}
.p95-n{flex:none;width:22px;height:22px;border-radius:50%;display:grid;place-items:center;font:600 12px var(--sans);background:var(--inset);color:var(--text);border:1px solid var(--border-strong)}
.p95-steps li.ok .p95-n{background:var(--green-soft);color:var(--green-ink,var(--green));border-color:color-mix(in srgb,var(--green) 45%,var(--border))}
.p95-t{flex:1;min-width:0;font-size:12.5px;color:var(--text)}
.p95-t b{display:block;font-weight:600}
.p95-t .sub{display:block;margin-top:2px;font-size:12px;color:var(--text-2)}
.p95-t code{font:12px var(--mono);overflow-wrap:anywhere}
.p95-a{flex:none;display:flex;gap:8px;align-items:center}
.p95-where{margin:6px 0 0;font-size:12px;color:var(--text-2)}
.p95-where code{font:12px var(--mono);color:var(--text)}
.p95-steps .ak-secret{display:block;margin-top:8px}
@media (max-width:760px){
  #api-keys .ch .end{flex-wrap:wrap;justify-content:flex-end}
  .p95-steps li{flex-wrap:wrap}
  .p95-a{width:100%;padding-left:34px}
  .p95-a .btn{min-height:44px;flex:1;justify-content:center}
  .p95-where{display:none}
}</style>`);

  // Header: the new button sits between Pair Whisper Dictate and Create key (one panel open at a time, like Pair).
  const end = card.querySelector(".ch .end");
  const create = [...end.querySelectorAll("button")].find((b) => /Create key/.test(b.textContent));
  const open = /^p-(open|copied|http)$/.test(S);
  create.insertAdjacentHTML("beforebegin", `<button type="button" class="btn sm" aria-expanded="${open}" aria-controls="p95-panel">${ic("phone")}iPhone share</button>`);

  if (open) {
    const http = S === "p-http", copied = S === "p-copied";
    const s1 = http
      ? `<li><span class="p95-n" aria-hidden="true">1</span><span class="p95-t"><b>No certificate — plain http</b><span class="akp-amber">${ic("alert")}Your recordings travel unencrypted on this network. Run <code>make tls</code> for HTTPS.</span></span></li>`
      : `<li><span class="p95-n" aria-hidden="true">1</span><span class="p95-t"><b>Trust this machine’s certificate</b><span class="sub">Install it in Settings, then turn it on in General → About → Certificate Trust Settings.</span></span><span class="p95-a"><a class="btn sm" href="#">${ic("dl")}Download certificate</a></span></li>`;
    const s2 = `<li class="${copied ? "ok" : ""}"><span class="p95-n" aria-hidden="true">${copied ? "✓" : "2"}</span><span class="p95-t"><b>Copy the setup code</b><span class="sub">${copied ? "Copied. Shown once — the shortcut keeps it." : "Makes an upload-only key named “iPhone share”."}</span>${copied ? `<code class="ak-secret" aria-label="Setup code">${CODE}</code>` : ""}</span><span class="p95-a"><button type="button" class="btn sm${copied ? "" : " primary"}">${ic(copied ? "check" : "copy")}${copied ? "Copy again" : "Copy setup code"}</button></span></li>`;
    const s3 = `<li><span class="p95-n" aria-hidden="true">3</span><span class="p95-t"><b>Add the shortcut</b><span class="sub">When it asks for <b style="display:inline">Setup code</b>, paste.</span></span><span class="p95-a"><a class="btn sm${copied ? " primary" : ""}" href="#" target="_blank" rel="noopener">${ic("ext")}Add the shortcut</a></span></li>`;
    const s4 = `<li><span class="p95-n" aria-hidden="true">4</span><span class="p95-t"><b>Share a file</b><span class="sub">In Voice Memos, Files or Photos: Share → <b style="display:inline">Send to Whisper</b>. It shows up in History.</span></span></li>`;
    const right = copied ? `<button type="button" class="btn sm">Done</button>` : `<button type="button" class="btn sm ghost">Close</button>`;
    // Inside the card, after the lead line (where the Pair panel goes); one panel at a time.
    card.querySelector(".ak-lead").insertAdjacentHTML("afterend", `<div class="akp" id="p95-panel" role="group" aria-labelledby="p95-title">
      <div class="akp-h"><b>${ic("phone")}<span id="p95-title">Send from iPhone</span></b><span class="end">${right}</span></div>
      <p class="p95-where">Do these steps on the iPhone, in Safari, at <code>${ADDR}</code>.</p>
      <ol class="p95-steps" aria-label="Setup steps">${s1}${s2}${s3}${s4}</ol></div>`);
    return done();
  }

  if (S === "p-set" || S === "p-revoke") {
    const conf = S === "p-revoke"
      ? `<div class="confirm ak-conf" role="alertdialog" aria-labelledby="p95-cf"><p id="p95-cf">Revoke 'iPhone share'? The shortcut stops sending at once; set it up again to undo.</p><div class="cbtns"><button type="button" class="btn sm">Cancel</button><button type="button" class="btn sm dangerfill">Revoke</button></div></div>`
      : "";
    card.querySelector("ul.ak-list").insertAdjacentHTML("afterbegin", `<li class="ak-row" aria-label="iPhone share" data-p95="1">
      <div class="ak-top"><div class="ak-main">
        <div class="ak-l1"><span class="ak-dev">${ic("phone")}</span><b class="ak-name">iPhone share</b><code class="ak-prefix">wa_upl_EXAMPLE…</code></div>
        <div class="ak-l2w"><div class="ak-l2" aria-label="Opens"><span class="ak-scope">Upload only</span></div></div>
        <div class="ak-l3">Last used 2 min ago · 3 today / 9 this week · made 15 Dec</div>
      </div><div class="ak-acts">
        <button type="button" class="btn sm ghost" aria-label="Edit iPhone share">Edit</button>
        <button type="button" class="btn sm ghost danger" aria-label="Revoke iPhone share" aria-expanded="${S === "p-revoke"}">Revoke</button>
      </div></div>${conf}</li>`);
  }
  done();
})();
