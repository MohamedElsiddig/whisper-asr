"""#60 sheet builder (design only). Run on the host: python3 -I design/whisper-ui/tools/p60-sheet.py
Writes design/whisper-ui/mockups/p60-tts.html: self-contained (the app's real styles.css, Inter + JetBrains Mono as base64,
the approved #56 renderer + the #60 patcher; the Workers & models fragment is the approved #57 card dumped by p60-review.cjs).
Reads web/ files, never writes them."""
import base64, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
css = (ROOT / "web/src/styles.css").read_text()
j56 = (UI / "changes/56-home-assistant.js").read_text()
j60 = (UI / "changes/60-tts.js").read_text()
models = (UI / "review-out/p60-tts/raw/models-57.html").read_text()
# approved #57 row CSS (the fragment uses its p57- classes)
import re as _re
css57 = _re.search(r"const CSS = `(.*?)`;", (UI / "changes/57-english-engines.js").read_text(), _re.S).group(1)
# React sets radio state as a property, so the dump has none: restore the shipped defaults (Final Large-v3, Live Turbo)
_n = [0]
def _chk(m):
    _n[0] += 1
    return m.group(0).replace('type="radio"', 'type="radio" checked') if _n[0] in (2, 3) else m.group(0)
models = _re.sub(r'<input type="radio"[^>]*>', _chk, models.replace(' checked=""', ''))
assert "/Users/" not in models.replace("/Users/&lt;name&gt;", "")
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((ROOT / f"web/node_modules/@fontsource/inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((ROOT / "web/node_modules/@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"

# (id, title, base, state, note)   base: a #56 card state, or "models"
SECTIONS = [
    ("s60a", "60a · Text-to-speech listener row", "list", "list", "Same card, same Network access, ports 10310–10319, allowlist and columns. Tag “Text-to-speech”; engine Paradee · voice · CPU; No GPU needed."),
    ("s60a2", "60a · Empty card · third preset", "empty", "empty", "Speak · English · Paradee (Heart) :10314 next to the two approved presets."),
    ("s60a3", "60a · Add listener → Text-to-speech", "list", "form", "Kind seg first. Engine read-only (one engine). Arabic disabled: “Arabic voice: not chosen yet.” No GPU sharing, Dictionary or History."),
    ("s60a4", "60a · Add it in Home Assistant", "list", "howto", "The approved three steps; step 3 is Text-to-speech + Voice."),
    ("s60a5", "60a · Error: Paradee missing", "list", "errors", "Approved 56j pattern: red pill + one line with the way out."),
    ("s60b", "60b · Workers & models · Voices group", "models", "models", "Paradee 8.45 MB, CPU, Apache-2.0, pinned v1.2, Remove; Arabic voice slot: not chosen yet."),
    ("s60b2", "60b · Paradee not downloaded", "models", "models-dl", "Download · 8.45 MB."),
    ("s60b3", "60b · Downloading", "models", "models-prog", "Shared .mdl progress line + Cancel."),
    ("s60b4", "60b · Hash check failed", "models", "models-err", "The file is deleted and not used; Retry download."),
    ("s60c", "60c · Voice picker (option A, recommended)", "list", "voices", "Four cards: name, accent · gender, id · UTMOS (subtle), Play each. Default af_heart."),
    ("s60c2", "60c · A sample playing", "list", "voices-playing", "Stop + progress + time on the playing card; one sample at a time."),
    ("s60c3", "60c · Voice picker (option B)", "list", "voices-b", "Select + one Play sample button."),
    ("s60c4", "60c · Row Test", "list", "test", "Test speaks the fixed sample through the listener's own port and offers Play."),
    ("s60d", "60d · Last requests (Text-to-speech)", "list", "requests", "Characters, voice, audio seconds, generation time, result. Never the text."),
]

def section(sid, title, base, state, note):
    return f"""<section class="sh" id="{sid}"><h2 class="shh">{title} <span>[sample data]</span></h2><p class="shn">{note}</p>
<div class="frames"><div class="fr d"><div class="lab">Desktop</div><div class="stpanel sysgrid" data-base="{base}" data-state="{state}"></div></div>
<div class="fr p"><div class="lab">Phone 375</div><div class="stpanel sysgrid" data-base="{base}" data-state="{state}"></div></div></div></section>"""

html = f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#60 Text-to-speech (Paradee) — proposed</title>
<style>{fonts}</style><style>{css}</style><style>{css57}</style>
<style>
html,body{{height:auto}} body{{padding:24px 28px 60px;background:var(--bg)}}
.top{{display:flex;align-items:center;gap:14px;margin-bottom:8px}} .top h1{{margin:0;font-size:20px}} .top .sp{{flex:1}}
.intro{{color:var(--muted);font-size:13px;max-width:110ch;margin:0 0 18px}}
.sh{{margin:0 0 34px}} .shh{{font-size:15px;margin:0 0 4px}} .shh span{{font-weight:500;color:var(--faint);font-size:12px}}
.shn{{margin:0 0 10px;color:var(--muted)}}
.frames{{display:flex;gap:22px;align-items:flex-start}}
.fr .lab{{font:600 11px var(--sans);text-transform:uppercase;letter-spacing:.05em;color:var(--faint);margin-bottom:6px}}
.fr.d{{flex:1;min-width:0}} .fr.p{{flex:none;width:375px}}
.fr .stpanel{{grid-template-columns:minmax(0,1fr)}}
/* the phone frame sits in a wide window: replay the shipped viewport rules for .mrow (<=1900px) and p57/p60 (<=760px) */
.fr.p .mrow{{grid-template-columns:minmax(0,1fr) auto}}
.fr.p .mrow .mspd{{grid-column:1/-1;order:3}}
.fr.p .mrow .mst{{grid-column:1/-1;justify-content:flex-start;order:4}}
.fr.p .mrow .mvram{{order:5}} .fr.p .mrow .merr{{order:6}} .fr.p .mdl .mdt{{flex-basis:100%}}
.fr.p .mrow .mid:has(.ktag){{flex-wrap:wrap;row-gap:4px}}
.fr.p .models .mrow.p60-slot .mst{{justify-content:flex-start;text-align:left}}
.fr.p .models .mst .btn{{height:36px}}
@media (max-width:1100px){{.frames{{flex-direction:column}}}}
</style></head><body>
<div class="top"><h1>#60 Text-to-speech (Paradee) · proposed</h1><span class="sp"></span>
<button type="button" class="btn sm" id="tg" aria-pressed="false">Dark theme</button></div>
<p class="intro">Design only. Text-to-speech is <b>another listener row in the approved #56 Home Assistant card</b> (System → Connections): same Network access,
ports 10310–10319, allowlist, HA copy block and Last requests. Paradee in System → Machines &amp; models (Workers &amp; models section) under a new
<b>Voices</b> group. Real tokens, fonts and classes from <code>web/src/styles.css</code>; same renderers as <code>changes/56-home-assistant.js</code> +
<code>changes/60-tts.js</code>. Paradee facts from its model card and the owner's wyoming-paradee notes (8.45 MB, 24 kHz, 4 voices, UTMOS, ~14× realtime on a Pi 5).
Addresses, requests, timings and the revision hash are <b>[sample]</b>. Phone frames reflow on the card width. CURRENT vs NEW captures on the real app:
<code>review-out/p60-tts/</code>.</p>
{"".join(section(*s) for s in SECTIONS)}
<script>window.__P56_SHEET = true; window.__P60_SHEET = true;</script>
<script>{j56}</script>
<script>{j60}</script>
<script>
var MODELS = {models!r};
P56.injectCss(); P60.injectCss();
document.querySelectorAll("[data-state]").forEach(function (el, i) {{
  var base = el.dataset.base, st = el.dataset.state;
  if (base === "models") el.innerHTML = '<section class="card" style="grid-column:1/-1">' + MODELS + '</section>';
  else el.innerHTML = P56.card(base);
  P60.patch(el, st);
  el.innerHTML = el.innerHTML.replace(/id="([a-z0-9-]+)"/g, function (m, id) {{ return 'id="' + id + '-' + i + '"'; }})
    .replace(/aria-(labelledby|describedby)="([a-z0-9-]+)"/g, function (m, a, id) {{ return 'aria-' + a + '="' + id + '-' + i + '"'; }})
    .replace(/name="(p56[a-z]*|p60v|_r_0_-final|_r_0_-live)"/g, function (m, n) {{ return 'name="' + n + '-' + i + '"'; }});
}});
var q = new URLSearchParams(location.search).get("theme");
function set(t) {{ document.documentElement.dataset.theme = t; var b = document.getElementById("tg"); b.textContent = t === "dark" ? "Light theme" : "Dark theme"; b.setAttribute("aria-pressed", String(t === "dark")); }}
set(q === "dark" ? "dark" : "light");
document.getElementById("tg").onclick = function () {{ set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); }};
</script></body></html>"""
out = UI / "mockups/p60-tts.html"
out.write_text(html)
print(out, len(html) // 1024, "KB")
