#!/usr/bin/env python3
"""
Builds a stakeholder progress checklist page from one Markdown file.

  python3 -I build_checklist.py --md docs/<x>-checklist.md [--notes docs/<x>-meeting-notes.md]
                                [--html docs/<x>-checklist.html] [--artifact <scratch>/<x>-checklist.html]

The .md is the single source of truth:
  # Title                       -> page title
  plain lines                   -> intro paragraphs
  ## Section                    -> a section; a following | table | becomes a table
  status cells start with ✅ / 🟡 / ⬜  -> Done / Partly / Not yet pills
  **Score:** line               -> recomputed from the status cells on every build
Original notes (optional, --notes): a Markdown file with "## <Section>" headings and numbered items
"1. **Title**" followed by indented body lines. A checklist section whose heading starts with the same
words (up to the first ":" or "(") gets each numbered row's original note shown under it.
--html: a standalone page (open locally / commit). --artifact: the same content without <html>/<head>,
theme tokens for light/dark, ready to publish with the Artifact tool (republish to the SAME url).
"""
import argparse, html, re, sys

PILL = {"✅": ("done", "Done"), "🟡": ("part", "Partly"), "⬜": ("todo", "Not yet")}

def key(heading: str) -> str:
    return re.split(r"[:(]", heading, 1)[0].strip().lower()

def read_notes(path):
    if not path:
        return {}
    text = open(path, encoding="utf-8").read()
    out = {}
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = part.partition("\n")
        body = body.split("\n---", 1)[0]
        items = [(m.group(1), " ".join(l.strip() for l in m.group(2).splitlines() if l.strip()))
                 for m in re.finditer(r"^\d+\. \*\*(.+?)\*\*\n((?:   .*\n?|\n(?=   ))*)", body, re.M)]
        if items:
            out[key(head)] = items
    return out

def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    for k, (c, t) in PILL.items():
        s = s.replace(k, f'<span class="pill {c}">{t}</span>')
    return s

def status_of(cells):
    return next((c[:1] for c in cells if c[:1] in PILL), None)

def recount(md):
    counts = {k: 0 for k in PILL}
    in_plan = False  # "## The plan…" (the phase table) isn't counted: phases would double-count the items
    for line in md.splitlines():
        if line.startswith("## "):
            in_plan = line[3:].strip().lower().startswith("the plan")
        if line.startswith("|") and "---" not in line and not in_plan:
            s = status_of([c.strip() for c in line.strip("|").split("|")])
            if s: counts[s] += 1
    total = sum(counts.values())
    score = f"**Score:** {counts['✅']} done · {counts['🟡']} partly · {counts['⬜']} not yet ({total} items)"
    return re.sub(r"^\*\*Score:\*\*.*$", score, md, flags=re.M), score

def body_html(md, notes):
    out, table, sec_notes, title = [], False, None, "Progress checklist"
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "): continue
            if not table:
                table = True
                out.append('<div class="tw"><table><thead><tr>' + "".join(f"<th>{inline(c)}</th>" for c in cells) + "</tr></thead><tbody>")
            else:
                tds = [inline(c) for c in cells]
                if sec_notes and cells[0].isdigit() and 0 < int(cells[0]) <= len(sec_notes) and len(tds) > 1:
                    t, b = sec_notes[int(cells[0]) - 1]
                    tds[1] += f'<div class="orig"><span>Original note · {html.escape(t)}</span>{inline(b)}</div>'
                out.append("<tr>" + "".join(f"<td>{c}</td>" for c in tds) + "</tr>")
            continue
        if table:
            out.append("</tbody></table></div>"); table = False
        if line.startswith("# "):
            title = line[2:].strip(); out.append(f"<h1>{inline(title)}</h1>")
        elif line.startswith("## "):
            sec_notes = notes.get(key(line[3:])); out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.strip():
            out.append(f"<p>{inline(line.lstrip('- '))}</p>")
    if table: out.append("</tbody></table></div>")
    return title, "\n".join(out)

LIGHT = "--bg:#f5f6f8;--card:#ffffff;--fg:#1b1f27;--muted:#596273;--line:#e1e5eb;--done:#1d6f3b;--doneb:#e2f3e7;--part:#835600;--partb:#fcefd2;--todo:#46505e;--todob:#eaedf1"
DARK = "--bg:#13161b;--card:#1b1f26;--fg:#e7e9ee;--muted:#9aa3b2;--line:#2b313b;--done:#86d9a0;--doneb:#173322;--part:#f1c46a;--partb:#372b11;--todo:#c5cbd4;--todob:#272c34;color-scheme:dark"
CSS = f""":root{{{LIGHT};--font-body:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;--font-display:"IBM Plex Sans Condensed","IBM Plex Sans",system-ui,sans-serif}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{{DARK}}}}}
:root[data-theme="dark"]{{{DARK}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.55 var(--font-body);margin:0}}
main{{max-width:1040px;margin:0 auto;padding-block:32px 56px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}}
h1{{font:600 30px/1.2 var(--font-display);margin:0 0 6px;text-wrap:balance}}h2{{font:600 19px/1.3 var(--font-display);margin:36px 0 10px;text-wrap:balance}}
p{{color:var(--muted);margin:6px 0;max-width:75ch}}strong{{color:var(--fg)}}
.tw{{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:var(--card)}}table{{width:100%;border-collapse:collapse;min-width:560px}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}}th{{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:600}}
tr:last-child td{{border-bottom:0}}td:first-child{{font-variant-numeric:tabular-nums}}
.pill{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}}
.done{{color:var(--done);background:var(--doneb)}}.part{{color:var(--part);background:var(--partb)}}.todo{{color:var(--todo);background:var(--todob)}}
.orig{{margin-top:6px;padding:6px 10px;border-left:3px solid var(--line);color:var(--muted);font-size:13px}}.orig span{{display:block;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.05em}}"""
FONTS = '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Condensed:wght@600&family=IBM+Plex+Sans:wght@400;600&display=swap">'

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True); ap.add_argument("--notes"); ap.add_argument("--html"); ap.add_argument("--artifact")
    a = ap.parse_args()
    md = open(a.md, encoding="utf-8").read()
    md, score = recount(md)
    open(a.md, "w", encoding="utf-8").write(md)
    title, body = body_html(md, read_notes(a.notes))
    if a.html:
        open(a.html, "w", encoding="utf-8").write(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>{FONTS}<style>{CSS}</style></head><body><main>\n{body}\n</main></body></html>')
    if a.artifact:
        open(a.artifact, "w", encoding="utf-8").write(f'<title>{html.escape(title)}</title>\n<meta name="claude:viewport-fit-sides" content="cover">\n{FONTS}\n<style>{CSS}</style>\n<main>\n{body}\n</main>')
    print(score.replace("**", ""))

if __name__ == "__main__":
    sys.exit(main())
