"""#56 sheet builder (design only). Run on the host with: python3 -I design/whisper-ui/tools/p56-sheet.py
Writes design/whisper-ui/mockups/p56-home-assistant.html: self-contained (the app's real styles.css, Inter and
JetBrains Mono embedded as base64, the same renderer the live injection uses). Reads web/ files, never writes them."""
import base64, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
css = (ROOT / "web/src/styles.css").read_text()
js = (UI / "changes/56-home-assistant.js").read_text()
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((ROOT / f"web/node_modules/@fontsource/inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((ROOT / "web/node_modules/@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"

SECTIONS = [
    ("s56a", "56a · Connections tab", "tab", "Seventh System tab, appended last. Phone: 2 per row, Connections alone on row 4."),
    ("s56b", "56b · Card, empty / off", "empty", "Nothing exists until the owner adds a listener. Network access: Only this machine, set from the UI (no .env)."),
    ("s56b2", "56b · Network access: choose the address", "net-panel", "Addresses detected by the host helper; Docker/VPN greyed with a reason; ports; one warning; Apply restarts the app."),
    ("s56b3", "56b · Network access: applying", "net-progress", "Live steps like #50i; Reconnecting… while the app restarts."),
    ("s56b4", "56b · Network access: a transcription is running", "net-busy", "Refused with a clear message and Wait and apply automatically."),
    ("s56b5", "56b · Network access: done", "net-done", "Reachable on the chosen address; Change… / Turn off (same progress back to Only this machine)."),
    ("s56c", "56c · Listeners table", "list", "One row per listener: name, port, language, engine, allowlist, status, last request, on/off."),
    ("s56d", "56d · Add / edit listener", "form", "Inline form in the shipped .wform box (like Workers → Edit)."),
    ("s56d2", "56d · Validation", "form-errors", "Errors under the field, in words, with a red border + icon (never colour alone)."),
    ("s56d3", "56d · Parakeet v2 on GPU", "form-gpu", "Runs on CPU · GPU; on GPU the sharing control applies. LM Studio model dropdown and Loaded in LM Studio now."),
    ("s56d4", "56d · Force unload", "form-force", "Manual override while LM Studio is answering, behind a confirm."),
    ("s56c2", "56c · Parakeet on GPU in the table", "list-gpu", "GPU sharing column reads Smart for a GPU Parakeet row."),
    ("s56e", "56e · Engine picker, English-only guard", "engine-ar", "Arabic picked: Parakeet v2 and LFM3-Audio are disabled and say why."),
    ("s56f", "56f · Security warnings", "security", "Amber: open to the LAN. Red: Any address. Red: refused to start (LAN, empty allowlist)."),
    ("s56g", "56g · Test", "test", "Sends a built-in English phrase from this machine; one result line under the row."),
    ("s56h", "56h · Add it in Home Assistant", "howto", "Details: the three HA steps with host and port Copy buttons."),
    ("s56i", "56i · Last requests", "requests", "Memory only, last 20. Fallback, blocked and busy rows are marked in words."),
    ("s56j", "56j · Error states", "errors", "Engine missing, port in use, LM Studio down (fallback answers), worker busy."),
    ("s56k", "56k · Mac host note", "mac", "On the Mac app: the caller's address is hidden by Docker Desktop. Recommend the laptop."),
    ("s56n", "56n · Conversation proxy (LM Studio)", "proxy", "Small card under Home Assistant: port 10320, API key shown once, model choice, HA copy block, last turns."),
    ("s56n2", "56n · Proxy error states", "proxy-errors", "Port 1234 refused (LM Studio's own port), LM Studio down, model not found, 401 count."),
]

def section(sid, title, state, note):
    return f"""<section class="sh" id="{sid}"><h2 class="shh">{title} <span>[sample data]</span></h2><p class="shn">{note}</p>
<div class="frames"><div class="fr d"><div class="lab">Desktop</div><div class="stpanel sysgrid" data-state="{state}"></div></div>
<div class="fr p"><div class="lab">Phone 375</div><div class="stpanel sysgrid" data-state="{state}"></div></div></div></section>"""

TABS = "".join(f'<button type="button" role="tab" aria-selected="{"true" if t == "Connections" else "false"}">{t}</button>' for t in
               ["This machine", "Workers & models", "Documents", "Storage & access", "Dictionary", "Wording", "Connections"])

html = f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#56 Home Assistant (Wyoming) — proposed</title>
<style>{fonts}</style><style>{css}</style>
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
.stbar.mock{{position:static;margin:0;padding:0}}
.fr.p .sttabs{{display:flex;width:100%}} .fr.p .sttabs [role=tab]{{flex:1 1 calc(50% - 4px);height:40px;padding:0 10px;font-size:13.5px;justify-content:center}}
@media (max-width:1100px){{.frames{{flex-direction:column}}}}
</style></head><body>
<div class="top"><h1>#56 Home Assistant (Wyoming) · proposed</h1><span class="sp"></span>
<button type="button" class="btn sm" id="tg" aria-pressed="false">Dark theme</button></div>
<p class="intro">Design only. System → <b>Connections</b> → <b>Home Assistant (Wyoming)</b>. Real tokens, fonts and component classes from
<code>web/src/styles.css</code>; the same renderer as <code>changes/56-home-assistant.js</code>. All addresses, names, requests and latencies are
<b>[sample]</b>: Home Assistant 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, migration range 10310–10319. Phone frames reflow on the card width
(container query), the way the System cards do. CURRENT vs NEW captures on the real app are in <code>review-out/p56-home-assistant/</code>.</p>
<section class="sh" id="s56a"><h2 class="shh">56a · Connections tab <span>[sample data]</span></h2><p class="shn">{SECTIONS[0][3]}</p>
<div class="frames"><div class="fr d"><div class="lab">Desktop</div><div class="stbar mock"><div class="sttabs" role="tablist" aria-label="System sections">{TABS}</div></div></div>
<div class="fr p"><div class="lab">Phone 375</div><div class="stbar mock"><div class="sttabs" role="tablist" aria-label="System sections">{TABS}</div></div></div></div></section>
{"".join(section(*s) for s in SECTIONS[1:])}
<script>window.__P56_SHEET = true;</script>
<script>{js}</script>
<script>
P56.injectCss();
document.querySelectorAll("[data-state]").forEach(function (el, i) {{
  el.innerHTML = P56.card(el.dataset.state).replace(/id="(h-ha|h-px|p56-card|p56-proxy|p56-fh|p56-lang)"/g, function (m, id) {{ return 'id="' + id + '-' + i + '"'; }})
    .replace(/aria-labelledby="(h-ha|h-px|p56-fh|p56-lang)"/g, function (m, id) {{ return 'aria-labelledby="' + id + '-' + i + '"'; }});
}});
var q = new URLSearchParams(location.search).get("theme");
function set(t) {{ document.documentElement.dataset.theme = t; var b = document.getElementById("tg"); b.textContent = t === "dark" ? "Light theme" : "Dark theme"; b.setAttribute("aria-pressed", String(t === "dark")); }}
set(q === "dark" ? "dark" : "light");
document.getElementById("tg").onclick = function () {{ set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); }};
</script></body></html>"""
out = UI / "mockups/p56-home-assistant.html"
out.write_text(html)
print(out, len(html) // 1024, "KB")
