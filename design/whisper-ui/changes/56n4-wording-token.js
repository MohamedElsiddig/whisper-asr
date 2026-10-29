/**
 * #56n4 Wording · optional "LM Studio token" — PROPOSED, review only. Not imported by the app.
 * One shared LM Studio token for Wording, Clean up and the conversation proxy (56n3 reads it).
 * Injected on the real System → Wording page by tools/p56n3-review.cjs (window.__S52 = { state: "set" | "unset" | "err" }),
 * or inlined into mockups/p56-home-assistant.html (window.__P56_SHEET = true; P56W.row(state)).
 * Only for the LM Studio source (Ollama has no auth). Reuses .kv.tm .field .btn.sm .sub .tmsub. Sample token, never real.
 */
(function () {
  const W = (window.P56W = window.P56W || {});
  W.css = `
.tmodel .p56t-dd .field.bad{border-color:var(--red);box-shadow:0 0 0 3px var(--red-soft)}
.tmodel .p56t-err{flex-basis:100%;display:flex;gap:5px;align-items:flex-start;font-size:12px;font-weight:500;color:var(--red)}
.tmodel .p56t-err svg{width:13px;height:13px;flex:none;margin-top:2px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.tmodel .p56t-b{display:inline-flex;gap:8px}
.tmodel .p56t-b .btn{margin-left:0}
@media (max-width:720px){ .tmodel .p56t-dd .field input{font-size:16px} .tmodel .p56t-b{flex:1 1 100%} .tmodel .p56t-dd .btn{height:36px;flex:1} }
`;
  const warn = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>';
  const b = (t, cls, extra) => `<button type="button" class="btn sm ${cls || ""}" ${extra || ""}>${t}</button>`;
  W.row = function (state) {
    const err = state === "err", unset = state === "unset";
    const input = `<span class="field${err ? " bad" : ""}"><input id="tm-token" type="password" autocomplete="off" spellcheck="false"
      ${unset ? 'placeholder="Not set"' : 'value="lmstudio-token-sample"'} aria-describedby="tm-token-hint${err ? " tm-token-err" : ""}"${err ? ' aria-invalid="true"' : ""}></span>`;
    return `<dt class="p56t-dt"><label for="tm-token">LM Studio token</label></dt>
      <dd class="p56t-dd">${input}<span class="p56t-b">${b("Save", "", unset ? "disabled" : "")}${unset ? "" : b("Clear", "ghost")}</span>
        ${err ? `<span class="p56t-err" id="tm-token-err" role="alert">${warn}LM Studio refused the token — check it in LM Studio → Developer → Server Settings.</span>` : ""}
        <span id="tm-token-hint" class="sub tmsub">Optional · only needed if LM Studio requires authentication.</span></dd>`;
  };
  W.injectCss = function () {
    let st = document.getElementById("p56t-css");
    if (!st) { st = document.createElement("style"); st.id = "p56t-css"; document.head.appendChild(st); }
    st.textContent = W.css;
  };
  W.apply = function (o) {
    W.injectCss();
    const base = document.getElementById("tm-base");
    const dd = base && base.closest("dd");
    if (dd && o.state) dd.insertAdjacentHTML("afterend", W.row(o.state));
    window.__S52_APPLIED = true;
  };
  if (!window.__P56_SHEET) W.apply(window.__S52 || {});
})();
