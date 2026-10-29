"""#57 sheet builder (design only). Run on the host: python3 -I design/whisper-ui/tools/p57-sheet.py
Writes design/whisper-ui/mockups/p57-english-engines.html: self-contained (the app's real styles.css, Inter and
JetBrains Mono as base64, the icon sprite, and the NEW fragments dumped from the real page by tools/p57-dump.cjs).
Phone frames are srcdoc iframes 375 px wide, so the app's own media queries apply. Reads web/ files, never writes them."""
import base64, html as H, json, pathlib, re

ROOT = pathlib.Path(__file__).resolve().parents[3]
UI = ROOT / "design/whisper-ui"
css = (ROOT / "web/src/styles.css").read_text()
frag = json.loads((UI / "review-out/p57-english-engines/raw/fragments.json").read_text())
fonts = ""
for w in (400, 500, 600, 700):
    b = base64.b64encode((ROOT / f"web/node_modules/@fontsource/inter/files/inter-latin-{w}-normal.woff2").read_bytes()).decode()
    fonts += f"@font-face{{font-family:Inter;font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"
b = base64.b64encode((ROOT / "web/node_modules/@fontsource/jetbrains-mono/files/jetbrains-mono-latin-400-normal.woff2").read_bytes()).decode()
fonts += f"@font-face{{font-family:'JetBrains Mono';font-weight:400;src:url(data:font/woff2;base64,{b}) format('woff2')}}\n"


def clean(s):
    s = re.sub(r"01[0-9A-HJKMNP-TV-Z]{24}", "job-id", s)  # ULIDs (job / worker ids) never ship in the sheet
    s = re.sub(r"/Users/[^/\s\"'<]+", "/Users/you", s)
    # keep the first 3 transcript lines only (already masked as [sample])
    s = re.sub(r"(<ol class=\"segs[^>]*>)((?:<li.*?</li>){3}).*?(</ol>)", r"\1\2\3", s, flags=re.S)
    return s


WRAP = {".models": True}
SECTIONS = [
    ("57a", "Model rows · this Mac", "rows", True, "Parakeet v2 and LFM3-Audio after Large-v3: English only chip, licence line, LM Studio-backed LFM3."),
    ("57a2", "Model rows · laptop, Runs on CPU", "rows-lx", True, "Runs on CPU · GPU with the consequence in one line. Unload / Remove as on the other rows."),
    ("57a3", "Model rows · laptop, Runs on GPU", "rows-lx-gpu", True, "GPU: 2.5 GB files, about 3 GB VRAM, swaps with Large-v3."),
    ("57b", "Job page · fallback note (language)", "fb-ar", False, "Asked for Parakeet v2 · Arabic detected · transcribed with Large-v3."),
    ("57b2", "Job page · fallback note (LM Studio down)", "fb-lms", False, "Asked for LFM3-Audio · LM Studio wasn't running · transcribed with Large-v3."),
    ("57c", "Options · Parakeet + Auto", "opts-auto", False, "Auto: English → Parakeet v2 · anything else → Large-v3."),
    ("57c2", "Options · model picker", "opts-menu", False, "Grouped: Any language / English only."),
    ("57c3", "Options · Parakeet + Arabic", "opts-ar", False, "Arabic uses Large-v3 — Parakeet v2 is English only."),
    ("57d", "Default radios + fallback picker", "radios", True, "Other languages use [Large-v3 ▾]."),
    ("57e", "Compare · B picker (English)", "cmp-en", False, "Any installed model except A; LFM3 disabled (no timestamps)."),
    ("57e2", "Compare · B picker (Arabic)", "cmp-ar", False, "English-only models disabled with the reason."),
    ("57f", "Live model · Auto", "live-auto", False, "Parakeet v2 shown, disabled: set the language to English."),
    ("57f2", "Live model · English", "live-en", False, "Parakeet v2 runs Live for English."),
    ("57g", "Dictionary card note", "dict", False, "Which engines use the words."),
    ("57g2", "Job page · Dictionary not used", "job-pk", False, "A Parakeet job says the Dictionary wasn't used."),
    ("57g3", "Options · names field with Parakeet", "opts-names", False, "Read-only names field and the reason."),
    ("57h", "Errors · this Mac", "err-mac", True, "Add-on missing (copy command); LM Studio not running."),
    ("57h2", "Errors · laptop", "err-lx", True, "Not enough VRAM → Run it on the CPU; LFM3 not loaded → Load."),
    ("57h3", "Errors · picker", "opts-missing", False, "Greyed with the reason."),
    ("57i", "History · Model column + filter", "hist", False, "New names, fallback marker, filter."),
]

sprite = frag.get("__sprite", "")
P57CSS = re.search(r"const CSS = `(.*?)`;", (UI / "changes/57-english-engines.js").read_text(), re.S).group(1)


def body(state, wrap):
    f = clean(frag.get(state, ""))
    return f'<div class="card">{f}</div>' if wrap else f


def iframe(state, wrap):
    doc = f"""<!doctype html><html data-theme="light"><head><meta name="viewport" content="width=375">
<script>for (const s of parent.document.querySelectorAll('style')) document.write(s.outerHTML);
document.documentElement.dataset.theme = parent.document.documentElement.dataset.theme;</script>
<style>html,body{{height:auto;overflow:visible}} body{{padding:10px;background:var(--bg)}}</style></head>
<body><div style="display:none">{sprite}</div>{body(state, wrap)}</body></html>"""
    return f'<iframe class="ph" title="Phone 375" srcdoc="{H.escape(doc, quote=True)}" onload="this.style.height=(this.contentDocument.body.scrollHeight+24)+\'px\'"></iframe>'


secs = "".join(
    f"""<section class="sh" id="s{sid}"><h2 class="shh">{sid} · {t} <span>[sample data]</span></h2><p class="shn">{n}</p>
<div class="frames"><div class="fr d"><div class="lab">Desktop</div>{body(st, w)}</div>
<div class="fr p"><div class="lab">Phone 375</div>{iframe(st, w)}</div></div></section>"""
    for sid, t, st, w, n in SECTIONS
)
toc = " · ".join(f'<a href="#s{s[0]}">{s[0]}</a>' for s in SECTIONS)

out = f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>#57 English fast engines (Parakeet v2 + LFM3-Audio) — proposed</title>
<style>{fonts}</style><style>{css}</style><style>{P57CSS}</style>
<style>
html,body{{height:auto;overflow:visible}} body{{padding:24px 28px 60px;background:var(--bg)}}
.top{{display:flex;align-items:center;gap:14px;margin-bottom:8px;height:auto;padding:0;background:none;border:0}} .top h1{{margin:0;font-size:20px}} .top .sp{{flex:1}}
.intro{{color:var(--muted);font-size:13px;max-width:120ch;margin:0 0 6px}} .toc{{font-size:12px;margin:0 0 20px}} .toc a{{color:var(--primary)}}
.sh{{margin:0 0 34px}} .shh{{font-size:15px;margin:0 0 4px}} .shh span{{font-weight:500;color:var(--faint);font-size:12px}}
.shn{{margin:0 0 10px;color:var(--muted)}}
.frames{{display:flex;gap:22px;align-items:flex-start}}
.fr .lab{{font:600 11px var(--sans);text-transform:uppercase;letter-spacing:.05em;color:var(--faint);margin-bottom:6px}}
.fr.d{{flex:1;min-width:0}} .fr.p{{flex:none;width:375px}}
.ph{{width:375px;height:600px;border:1px solid var(--border);border-radius:12px;background:var(--bg)}}
@media (max-width:1100px){{.frames{{flex-direction:column}}}}
</style></head><body>
<div style="display:none">{sprite}</div>
<div class="top"><h1>#57 English fast engines — Parakeet v2 + LFM3-Audio <span class="muted" style="font-size:13px;font-weight:500">proposed · design only</span></h1><span class="sp"></span>
<button type="button" class="btn sm" id="tg" aria-pressed="false">Dark theme</button></div>
<p class="intro">Fragments are the NEW states injected on the real console (:9000) by <code>changes/57-english-engines.js</code>, rendered with the app's own
styles.css. Laptop rows are drawn on the Mac page. Parakeet / LFM3 rows, states and model values are [sample]; transcript lines are masked [sample];
ids are replaced. Interactive controls are static. CURRENT vs NEW comparisons: <code>review-out/p57-english-engines/*.png</code>. Spec: <code>mockups/p57-english-engines.md</code>.</p>
<p class="toc">{toc}</p>
{secs}
<script>
function set(t) {{ document.documentElement.dataset.theme = t; var b = document.getElementById("tg"); b.textContent = t === "dark" ? "Light theme" : "Dark theme"; b.setAttribute("aria-pressed", String(t === "dark"));
  document.querySelectorAll("iframe.ph").forEach(function (f) {{ try {{ f.contentDocument.documentElement.dataset.theme = t; }} catch (e) {{}} }}); }}
var q = new URLSearchParams(location.search).get("theme"); if (q) set(q);
document.getElementById("tg").onclick = function () {{ set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); }};
document.querySelectorAll("a[href^='#/']").forEach(function (a) {{ a.removeAttribute("href"); }});
</script></body></html>"""
dest = UI / "mockups/p57-english-engines.html"
dest.write_text(out)
print("wrote", dest, len(out))
