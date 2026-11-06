"""#67 sheets (design only). Run on the host: python3 -I design/whisper-ui/tools/p67-sheet.py <live-css-file>
Writes design/whisper-ui/mockups/p67-cloud-<surface>.html (67a … 67e), each self-contained: every frame is an iframe
(srcdoc) holding a snapshot of the NEW markup taken from the live page by tools/p67-review.cjs (KEEP=1), the deployed
CSS (relative @font-face rules swapped for embedded Inter / JetBrains Mono / Noto Sans Arabic) plus the #67 prototype
CSS from changes/67-cloud.js, desktop 1280 px and phone 390 px, light/dark toggle. Never writes web/."""
import base64, html, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
RAW = UI / "review-out/p67-cloud/raw"
css = re.sub(r"@font-face\s*{[^}]*}", "", pathlib.Path(sys.argv[1]).read_text())
js = (UI / "changes/67-cloud.js").read_text()
p67css = js.split("const CSS = `", 1)[1].split("`;", 1)[0]
F = ROOT / "web/node_modules/@fontsource"
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((F / f"inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((F / "jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
STATIC = (".li-dlg,.optsheet{position:static!important;transform:none!important;max-height:none!important;inset:auto!important;"
          "margin:0 auto!important;width:auto!important;max-width:520px}.li-dlg .lb{max-height:none!important;overflow:visible!important}")

SURF = {
    "a-cloud-form": ("67a · Add / edit a cloud worker", [
        ("67a1-a1", "67a1 · Add worker chooser: a third choice, “Use a cloud service”", ""),
        ("67a2-a2", "67a2 · Cloud form · Groq · key tested", "Test lists models only: free, no audio."),
        ("67a3-a3", "67a3 · Cloud form · OpenAI · use my saved OpenAI key · approximate / deprecated chips", "The key is copied server-side; it never reaches the browser."),
        ("67a4-a4", "67a4 · Cloud form · the key is rejected", "")]),
    "b-workers-row": ("67b · Workers list row for a cloud worker", [
        ("67b1-b1", "67b1 · Groq row: cloud badge, price, privacy line, switch off", "No VRAM, idle, download, dashboard or Default radio."),
        ("67b2-b2", "67b2 · “Default for new transcriptions” on + who uses what", ""),
        ("67b3-b3", "67b3 · States: untested · rate limited · key rejected · no key", "")]),
    "c-new-transcription": ("67c · New transcription: worker select, privacy note, Live stays local", [
        ("67c1-c1", "67c1 · Worker list grouped Local / Cloud (drawn open)", ""),
        ("67c2-c2", "67c2 · Groq picked for this job", ""),
        ("67c3-c3", "67c3 · Groq is the default for new transcriptions", "")]),
    "d-job": ("67d · Job card + transcript header", [
        ("67d1-d1", "67d1 · Done on Groq: cloud badge + estimate", "Transcript, player and documents left out of the snapshot."),
        ("67d2-d2", "67d2 · Done on OpenAI gpt-4o-transcribe: + timestamps approximate", ""),
        ("67d3-d3", "67d3 · Failed on the cloud: Retry · Run on This Mac · Open Workers", ""),
        ("67d4-d4", "67d4 · Waiting for Groq's rate limit", "")]),
    "e-models": ("67e · System → Models", [
        ("67e-eA", "67e · A (recommended): cloud left out, one line pointing at Workers", ""),
        ("67e-eB", "67e · B: a Cloud group, nothing to download", "")]),
}


def frame(sid, vp, w):
    f = RAW / f"{sid}-{vp}.html"
    if not f.exists():
        return f'<p class="miss">missing {f.name}</p>'
    return f'<iframe class="fr-{vp}" style="width:{w}px" data-doc="{html.escape(f.read_text(), quote=True)}"></iframe>'


for key, (h1, items) in SURF.items():
    parts = []
    for sid, title, note in items:
        parts.append(f"""<section><h2>{title} <span>[sample data]</span></h2>{f'<p class="n">{note}</p>' if note else ''}
<div class="row"><div><div class="lab">Desktop (2560 capture, shown 1280)</div>{frame(sid, 'desktop', 1280)}</div>
<div><div class="lab">Phone 390</div>{frame(sid, 'phone', 390)}</div></div></section>""")
    out = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#67 {h1} — NEW states</title>
<style>body{{margin:0;font:14px system-ui;background:#0f172a;color:#e2e8f0;padding:20px}} h1{{font-size:22px;margin:0 0 4px}}
h2{{font-size:16px;margin:28px 0 4px}} h2 span{{color:#94a3b8;font-weight:400;font-size:13px}} .n,.top{{color:#cbd5e1;margin:0 0 8px}}
.row{{display:flex;gap:20px;align-items:flex-start;overflow-x:auto}} .lab{{color:#93c5fd;font-size:12px;margin-bottom:4px}}
iframe{{border:1px solid #334155;border-radius:8px;background:#fff;height:400px}} button.t{{font:600 13px system-ui;padding:6px 12px;border-radius:6px;border:1px solid #475569;background:#1e293b;color:#fff;cursor:pointer}}</style></head>
<body><h1>#67 Cloud transcription · {h1} — NEW states (proposed)</h1>
<p class="top">Snapshots of the built pages with the #67 prototype (changes/67-cloud.js) injected on the live app, real CSS and fonts.
Every cloud worker, key, price, cost and job state is [sample] — no real key. CURRENT vs NEW pairs: review-out/p67-cloud/.
<button class="t" id="tg">Dark</button></p>
{''.join(parts)}
<template id="st"><style>{fonts}{css}{p67css}{STATIC}
html,body{{margin:0;background:var(--bg)}} body{{padding:12px}}</style></template>
<script>
const ST=document.getElementById('st').innerHTML;
let dark=false;
const fit=f=>{{try{{f.style.height=(f.contentDocument.documentElement.scrollHeight+4)+'px'}}catch(e){{}}}};
document.querySelectorAll('iframe').forEach(f=>{{f.addEventListener('load',()=>{{fit(f);setTimeout(()=>fit(f),400)}});f.srcdoc='<!doctype html><html data-theme="light"><head><meta charset="utf-8">'+ST+'</head><body>'+f.dataset.doc+'</body></html>';}});
document.getElementById('tg').onclick=e=>{{dark=!dark;e.target.textContent=dark?'Light':'Dark';
document.querySelectorAll('iframe').forEach(f=>{{f.contentDocument.documentElement.dataset.theme=dark?'dark':'light';f.style.background=dark?'#0b0f17':'#fff';fit(f)}});}};
</script></body></html>"""
    path = UI / f"mockups/p67-cloud-{key}.html"
    path.write_text(out)
    print("wrote", path, len(out) // 1024, "KB")
