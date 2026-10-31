"""#65 sheet builder (design only). Run on the host: python3 -I design/whisper-ui/tools/p65-sheet.py <live-css-file>
Writes design/whisper-ui/mockups/p65-tts-engine-choice.html: self-contained. Each frame is an iframe (srcdoc) holding a
snapshot of the NEW card taken from the live page by tools/p65-review.cjs (KEEP=1), the deployed CSS (its relative
@font-face rules swapped for embedded Inter / JetBrains Mono / Noto Sans Arabic), desktop 1280 px and phone 375 px,
light/dark toggle. Reads web/node_modules fonts, never writes web/."""
import base64, html, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
RAW = UI / "review-out/p65-tts-engine-choice/raw"
css = pathlib.Path(sys.argv[1]).read_text()
css = re.sub(r"@font-face\s*{[^}]*}", "", css)
F = ROOT / "web/node_modules/@fontsource"
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((F / f"inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((F / "jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
ar = F / "noto-sans-arabic/files/noto-sans-arabic-arabic-400-normal.woff2"
if ar.exists():
    b = base64.b64encode(ar.read_bytes()).decode()
    fonts += f"@font-face{{font-family:'Noto Sans Arabic';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"

S = [
    ("65a", "65a · English: engine choice, LFM3-Audio picked (preset Speak EN (LFM3))", "Voices here are 65a alone (all four LFM3 voices); 65b filters them."),
    ("65b", "65a + 65b · English LFM3-Audio: only the English voices, Female = default", ""),
    ("65a2", "65a · English: Paradee (the default)", ""),
    ("65a3", "65a · This Mac: LFM3-Audio greyed, “not available here”", "Real Mac data."),
    ("65b2", "65a + 65b · Arabic: one engine (read-only line), Arabic voices only", ""),
    ("65c", "65c · English, LFM3-Audio not downloaded: still selectable, Download in Voices", "Nothing downloads by itself."),
    ("65c2", "65c · Arabic, LFM3-Audio downloading", ""),
    ("65e", "65e · Listener rows: LFM3-Audio names its GPU worker", "Sample listeners."),
]

def frame(sid, vp, w):
    f = RAW / f"{sid}-{vp}-light.html"
    if not f.exists():
        return f'<p class="miss">missing {f.name}</p>'
    body = f.read_text()
    return f'<iframe class="fr-{vp}" style="width:{w}px" data-doc="{html.escape(body, quote=True)}"></iframe>'

parts = []
for sid, title, note in S:
    parts.append(f"""<section><h2>{title} <span>[sample data]</span></h2>{f'<p class="n">{note}</p>' if note else ''}
<div class="row"><div><div class="lab">Desktop (2560 capture, shown 1280)</div>{frame(sid, 'desktop', 1280)}</div>
<div><div class="lab">Phone 390</div>{frame(sid, 'phone', 390)}</div></div></section>""")

out = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#65 Text-to-speech engine choice — NEW states</title>
<style>body{{margin:0;font:14px system-ui;background:#0f172a;color:#e2e8f0;padding:20px}} h1{{font-size:22px;margin:0 0 4px}}
h2{{font-size:16px;margin:28px 0 4px}} h2 span{{color:#94a3b8;font-weight:400;font-size:13px}} .n,.top{{color:#cbd5e1;margin:0 0 8px}}
.row{{display:flex;gap:20px;align-items:flex-start;overflow-x:auto}} .lab{{color:#93c5fd;font-size:12px;margin-bottom:4px}}
iframe{{border:1px solid #334155;border-radius:8px;background:#fff;height:400px}} button.t{{font:600 13px system-ui;padding:6px 12px;border-radius:6px;border:1px solid #475569;background:#1e293b;color:#fff;cursor:pointer}}</style></head>
<body><h1>#65 · Text-to-speech engine choice (DR-1) — NEW states</h1>
<p class="top">Snapshots of the built Connections card with the #65 prototype (changes/65-tts-engine-choice.js) injected on the live app, real CSS and fonts.
[sample]: gpu-laptop (192.168.1.50), HA 192.168.1.60, the LFM3-Audio row, listeners. CURRENT vs NEW pairs: review-out/p65-tts-engine-choice/.
<button class="t" id="tg">Dark</button></p>
{''.join(parts)}
<template id="st"><style>{fonts}{css}
html,body{{margin:0;background:var(--bg)}} body{{padding:12px}}</style></template>
<script>
const ST=document.getElementById('st').innerHTML;
let dark=false;
const fit=f=>{{try{{f.style.height=(f.contentDocument.documentElement.scrollHeight+4)+'px'}}catch(e){{}}}};
document.querySelectorAll('iframe').forEach(f=>{{f.addEventListener('load',()=>{{fit(f);setTimeout(()=>fit(f),400)}});f.srcdoc='<!doctype html><html data-theme="light"><head><meta charset="utf-8">'+ST+'</head><body>'+f.dataset.doc+'</body></html>';}});
document.getElementById('tg').onclick=e=>{{dark=!dark;e.target.textContent=dark?'Light':'Dark';
document.querySelectorAll('iframe').forEach(f=>{{f.contentDocument.documentElement.dataset.theme=dark?'dark':'light';f.style.background=dark?'#0b0f17':'#fff';fit(f)}});}};
</script></body></html>"""
(UI / "mockups/p65-tts-engine-choice.html").write_text(out)
print("wrote", UI / "mockups/p65-tts-engine-choice.html", len(out) // 1024, "KB")
