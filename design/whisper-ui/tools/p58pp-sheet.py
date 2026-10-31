"""#64 sheet builder (design only). Run on the host with: python3 -I design/whisper-ui/tools/p58pp-sheet.py
Writes design/whisper-ui/mockups/p58-proxy-parakeet-ha.html: self-contained (the app's real styles.css, Inter and
JetBrains Mono embedded as base64, the same renderers the live injection uses). Reads web/ files, never writes them."""
import base64, json, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
css = (ROOT / "web/src/styles.css").read_text()
js56 = (UI / "changes/56-home-assistant.js").read_text()
js64 = (UI / "changes/64-proxy-parakeet-idle.js").read_text()
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((ROOT / f"web/node_modules/@fontsource/inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((ROOT / "web/node_modules/@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"

ALL = "abcdefgh"
# (id, title, note, render-spec)
S = [
  ("A", "A · Conversation proxy: deltas forced by the built API (64a–64h)", None),
  ("a0", "APPROVED 56n + 56n3 (today's design, for reference)", "The approved card, unchanged.", {"approved": "proxy3"}),
  ("a1", "NEW · on, key already saved (64a fixed port · 64c masked lmp_ key · 64d Test · 64e Recent requests · 64h host:port)", "Normal state.", {"p": ALL, "s": "on"}),
  ("a2", "64c · first switch-on: the key is made and shown once", "PATCH enabled=true answers the key once; GET never returns it.", {"p": ALL, "s": "keynew"}),
  ("a3", "64c · Rotate key asks first", "POST /api/lm-proxy/key: the old key stops at once.", {"p": ALL, "s": "rotate"}),
  ("a4", "64d · Test passed", "POST /api/lm-proxy/test → listening, upstream_ok, models, latency.", {"p": ALL, "s": "test-ok"}),
  ("a5", "64d · Test: LM Studio not answering", "error text from the API, shortened.", {"p": ALL, "s": "test-down"}),
  ("a6", "64d · Test: token refused (auth = refused)", "", {"p": ALL, "s": "test-token"}),
  ("a7", "64d · Test: LM Studio needs a token (auth = required)", "", {"p": ALL, "s": "test-needtoken"}),
  ("a8", "64d · Test: the Always-use model is not in LM Studio's list", "Derived in the UI: model_mode=fixed and model ∉ test.models.", {"p": ALL, "s": "test-model"}),
  ("a9", "64b · Not listening: port_in_use", "", {"p": ALL, "s": "err-port_in_use"}),
  ("a10", "64b · Not listening: port_is_lmstudio", "", {"p": ALL, "s": "err-port_is_lmstudio"}),
  ("a11", "64b · Not listening: port_reserved", "", {"p": ALL, "s": "err-port_reserved"}),
  ("a12", "64b · Not listening: needs_allowlist", "56f strip reused.", {"p": ALL, "s": "err-needs_allowlist"}),
  ("a13", "64b · Not listening: no_key", "", {"p": ALL, "s": "err-no_key"}),
  ("a14", "64b · Not listening: bind_failed", "", {"p": ALL, "s": "err-bind_failed"}),
  ("a15", "64f · Refused callers (counters only)", "denied · unauthorized · busy, since the app started.", {"p": ALL, "s": "refused"}),
  ("a16", "64g · Warnings: Wording on another source, credentials in the URL, token saved for another host", "", {"p": ALL, "s": "warn"}),
  ("a17", "64g + 64h · Network access off (loopback bind / not published)", "", {"p": ALL, "s": "loopback"}),
  ("a18", "64h · Always use without a model (422 model_required)", "", {"p": ALL, "s": "fixed-err"}),
  ("B", "B · Parakeet v2 in a Home Assistant listener (MR) — 64i–64m", None),
  ("b0", "BUILT MU56 today: Parakeet greyed “arrives in a later update”", "Redrawn from WyomingForm.tsx.", {"h": "", "v": "form", "s": "ok"}),
  ("b1", "NEW · form, English, Parakeet v2 + Turbo fallback", "", {"h": "ijklm", "v": "form", "s": "ok"}),
  ("b2", "NEW · How this works open", "", {"h": "ijklm", "v": "form", "s": "how"}),
  ("b3", "NEW · Arabic picked: Parakeet greyed, Large-v3 selected", "Unchanged rule (56e).", {"h": "ijklm", "v": "form", "s": "ar"}),
  ("b4", "64m · form: add-on missing (Mac)", "", {"h": "ijklm", "v": "form", "s": "addon"}),
  ("b5", "64m · form: not on the worker", "", {"h": "ijklm", "v": "form", "s": "notworker"}),
  ("b6", "64i · empty card: preset", "", {"h": "ijklm", "v": "empty"}),
  ("b7", "64l · row + Details (Last requests with reasons)", "", {"h": "ijklm", "v": "details", "s": "ok"}),
  ("b8", "64l · Test passed", "", {"h": "ijklm", "v": "test", "s": "ok"}),
  ("b9", "64m · row: add-on missing, fallback answering", "", {"h": "ijklm", "v": "row", "s": "addon"}),
  ("b10", "64m · row: not on the worker", "", {"h": "ijklm", "v": "row", "s": "notworker"}),
  ("b11", "64m · row: not downloaded, no fallback", "", {"h": "ijklm", "v": "row", "s": "nofb"}),
  ("C", "C · Unload when idle, per model kind, per worker (64n–64p)", None),
  ("c1", "64n + 64o · This Mac (real kinds: Whisper + built-in text model)", "", {"i": "no", "w": "mac"}),
  ("c2", "64n + 64o · gpu-laptop [sample]: Whisper 5 min · text 5 min · LFM3-Audio 30 min (owner defaults)", "", {"i": "no", "w": "laptop"}),
  ("c3", "64n · gpu-laptop: voice set to Never", "", {"i": "no", "w": "laptop", "never": True}),
  ("c4", "64n option B · one select per model row (not recommended)", "", {"rowsel": True}),
  ("c5", "64p · Storage & access → Settings: the global row becomes a pointer", "", {"settings": True}),
]

def section(sid, title, note, spec):
    if spec is None:
        return f'<h2 class="part" id="{sid}">{title}</h2>'
    d = json.dumps(spec).replace('"', "&quot;")
    return f"""<section class="sh" id="{sid}"><h3 class="shh">{title} <span>[sample data]</span></h3>{f'<p class="shn">{note}</p>' if note else ''}
<div class="frames"><div class="fr d"><div class="lab">Desktop</div><div class="stpanel sysgrid" data-spec="{d}"></div></div>
<div class="fr p"><div class="lab">Phone 375</div><div class="stpanel sysgrid" data-spec="{d}"></div></div></div></section>"""

html = f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#64 Proxy deltas · Parakeet in Home Assistant · Unload when idle — proposed</title>
<style>{fonts}</style><style>{css}</style>
<style>
html,body{{height:auto}} body{{padding:24px 28px 60px;background:var(--bg)}}
.top{{display:flex;align-items:center;gap:14px;margin-bottom:8px;flex-wrap:wrap}} .top h1{{margin:0;font-size:20px}} .top .sp{{flex:1}}
.intro{{color:var(--muted);font-size:13px;max-width:110ch;margin:0 0 18px}}
.part{{font-size:17px;margin:34px 0 12px;padding-top:12px;border-top:1px solid var(--border)}}
.sh{{margin:0 0 30px}} .shh{{font-size:14px;margin:0 0 4px}} .shh span{{font-weight:500;color:var(--faint);font-size:12px}}
.shn{{margin:0 0 10px;color:var(--muted)}}
.frames{{display:flex;gap:22px;align-items:flex-start}}
.fr .lab{{font:600 11px var(--sans);text-transform:uppercase;letter-spacing:.05em;color:var(--faint);margin-bottom:6px}}
.fr.d{{flex:1;min-width:0}} .fr.p{{flex:none;width:375px}}
.fr .stpanel{{grid-template-columns:minmax(0,1fr)}}
body.phone{{padding:12px}} body.phone .fr.d{{display:none}} body.phone .fr.p{{width:100%}}
@media (max-width:1100px){{.frames{{flex-direction:column}} .fr.p{{width:100%;max-width:375px}}}}
</style></head><body>
<div class="top"><h1>#64 · proposed</h1><span class="sp"></span>
<button type="button" class="btn sm" id="tg" aria-pressed="false">Dark theme</button></div>
<p class="intro">Design only. <b>A</b> System → Connections → Conversation proxy: only the deltas the built <code>/api/lm-proxy</code> forces on the
approved 56n/56n3 card. <b>B</b> Parakeet v2 as the English Home Assistant listener's engine (stage MR) on the built MU56 form.
<b>C</b> Unload-when-idle per model kind on each worker. Real tokens, fonts and classes from <code>web/src/styles.css</code>; renderers
<code>changes/56-home-assistant.js</code> (approved) and <code>changes/64-proxy-parakeet-idle.js</code>. All values <b>[sample]</b>: Home Assistant
192.168.1.60, laptop 192.168.1.50 / gpu-laptop. CURRENT vs NEW captures: <code>review-out/p58-proxy-parakeet-ha/</code>.</p>
{"".join(section(*s) if len(s) == 4 else section(s[0], s[1], None, None) for s in S)}
<script>window.__P56_SHEET = true; window.__P64_SHEET = true;</script>
<script>{js56}</script>
<script>{js64}</script>
<script>
P56.injectCss(); P64.injectCss();
var settingsCard = '<section class="card"><div class="ch"><h2>Settings</h2></div><dl class="kv"><dt>Audio kept</dt><dd>7 days</dd><dt>Unload when idle</dt><dd><span class="p64-ptr">Set per model on each worker</span><button type="button" class="link">Open Machines &amp; models</button><span class="sub">· This Mac: Whisper 5 min, text model 5 min</span></dd><dt>Filter Whisper filler lines</dt><dd>On</dd></dl></section>';
var rowsel = '<section class="card"><div class="ch"><h2>Worker</h2><span class="note left">native MLX on this Mac</span></div><dl class="kv"><dt>Idle unload</dt><dd>after 5 min idle<span class="sub">· set per model below</span></dd></dl>'
  + '<ul style="list-style:none;margin:0;padding:0 13px 13px;display:flex;flex-direction:column;gap:6px">'
  + ['whisper-large-v3-turbo · Turbo · 1.6 GB', 'whisper-large-v3 · Large-v3 · 3.1 GB'].map(function (t, i) {{ return '<li class="mrow" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:8px 10px;border:1px solid var(--border);border-radius:var(--r-ctl)"><span class="mono" style="font-size:12.5px">' + t + '</span>' + P64.idleRowSel(i ? '10 min' : '5 min') + '</li>'; }}).join('') + '</ul></section>';
document.querySelectorAll("[data-spec]").forEach(function (el, i) {{
  var s = JSON.parse(el.dataset.spec), h;
  if (s.approved) h = P56.proxy(s.approved);
  else if (s.p) h = P64.proxy(s.p, s.s);
  else if (s.h !== undefined) h = P64.ha(s.h, s.v, s.s);
  else if (s.settings) h = settingsCard;
  else if (s.rowsel) h = rowsel;
  else h = '<section class="card"><div class="ch"><h2>' + (s.w === 'mac' ? 'Worker' : 'gpu-laptop') + '</h2><span class="note left">' + (s.w === 'mac' ? 'native MLX on this Mac' : 'CUDA worker · RTX 4070 8 GB') + '</span></div><dl class="kv"><dt>Unload when idle</dt><dd class="block">' + P64.idleBlock(s.i, s.w, {{ never: !!s.never }}) + '</dd></dl></section>';
  el.innerHTML = h.replace(/id="([a-z0-9-]+)"/g, function (m, id) {{ return 'id="' + id + '-' + i + '"'; }}).replace(/(for|aria-labelledby)="([a-z0-9-]+)"/g, function (m, a, id) {{ return a + '="' + id + '-' + i + '"'; }}).replace(/name="([^"]+)"/g, function (m, n) {{ return 'name="' + n + '-' + i + '"'; }});
}});
var q = new URLSearchParams(location.search);
if (q.get("phone")) document.body.classList.add("phone");
function set(t) {{ document.documentElement.dataset.theme = t; var b = document.getElementById("tg"); b.textContent = t === "dark" ? "Light theme" : "Dark theme"; b.setAttribute("aria-pressed", String(t === "dark")); }}
set(q.get("theme") === "dark" ? "dark" : "light");
document.getElementById("tg").onclick = function () {{ set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); }};
</script></body></html>"""
out = UI / "mockups/p58-proxy-parakeet-ha.html"
out.write_text(html)
print(out, len(html) // 1024, "KB")
