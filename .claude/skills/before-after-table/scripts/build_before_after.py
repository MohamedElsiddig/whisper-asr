#!/usr/bin/env python3
"""Build a before/after page from its Markdown source.

  python3 -I build_before_after.py --md <dir>/<name>-before-after.md --html <dir>/<name>-before-after.html

Recounts the status legend in the .md from the table rows (writes the .md back only if a count changed),
then writes a standalone HTML page: status chips that filter, a search box, one table per area.
Format: see ../SKILL.md. Python standard library only.
"""
import argparse, html, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))

# Colour slots in the template (s1..s7): green, teal, amber, blue, violet, grey, red.
# A status is matched to a slot by keyword; anything else takes the next free slot.
KEYWORDS = [
    (1, ("tested", "verified", "accepted", "signed off")),
    (5, ("design", "spec", "mockup")),
    (7, ("drop", "cancel", "rejected", "removed", "won't", "wont")),
    (3, ("await", "waiting", "review", "in test", "to test", "uat")),
    (4, ("branch", "staging", "in progress", "building", "partly", "partial")),
    (6, ("plan", "not yet", "backlog", "todo", "later")),
    (2, ("done", "live", "shipped", "released", "built")),
]


def slot_for(status, used):
    s = status.lower()
    for slot, words in KEYWORDS:
        if any(w in s for w in words) and slot not in used.values():
            return slot
    for slot in range(1, 8):
        if slot not in used.values():
            return slot
    return 6


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def inl(t):
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', t)
    return t


def is_legend(hdr):
    return len(hdr) >= 2 and hdr[0].lower() == "status" and hdr[1].lower() == "meaning"


def parse_tables(lines):
    """Yield (start_index, header, rows) for every Markdown table."""
    i = 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
            start, hdr, i = i, cells(lines[i]), i + 2
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append((i, cells(lines[i])))
                i += 1
            yield start, hdr, rows
        else:
            i += 1


def recount(lines):
    """Count rows per status (last column of every non-legend table) and fix the legend's Rows column."""
    counts, legend = {}, None
    for start, hdr, rows in parse_tables(lines):
        if is_legend(hdr):
            legend = (hdr, rows)
            continue
        if hdr[-1].lower() != "status":
            continue
        for _, r in rows:
            counts[r[-1]] = counts.get(r[-1], 0) + 1
    if not legend:
        sys.exit("No status legend table (| Status | Meaning | Rows |) found.")
    hdr, rows = legend
    names = [r[0] for _, r in rows if not r[0].startswith("**")]
    unknown = sorted(set(counts) - set(names))
    if unknown:
        sys.exit("Statuses used in tables but missing from the legend: " + ", ".join(unknown))
    total = sum(counts.values())
    changed = False
    for idx, r in rows:
        n = str(total) if r[0].startswith("**") else str(counts.get(r[0], 0))
        if r[0].startswith("**"):
            n = f"**{n}**"
        if r[-1] != n:
            r[-1] = n
            lines[idx] = "| " + " | ".join(r) + " |"
            changed = True
    return names, counts, total, changed


def build(lines, names, counts, total, template):
    used = {}
    for n in names:
        used[n] = slot_for(n, used)
    meanings = {}
    title, eyebrow, body = "", "", []
    i = 0
    while i < len(lines):
        l = lines[i]
        m = re.match(r"^<!--\s*eyebrow:\s*(.*?)\s*-->", l)
        if m:
            eyebrow = m.group(1); i += 1; continue
        if l.startswith("# "):
            title = l[2:].strip(); i += 1; continue
        if l.startswith("## "):
            h = l[3:].strip()
            sid = re.sub(r"[^a-z0-9]+", "-", h.lower()).strip("-")
            body.append(f'<h2 id="{sid}">{inl(h)}</h2>'); i += 1; continue
        if l.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
            hdr = cells(l); i += 2; rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(cells(lines[i])); i += 1
            if is_legend(hdr):
                for r in rows:
                    meanings[r[0]] = r[1]
                if body and body[-1].startswith("<h2"):
                    body.pop()  # the legend becomes the chips; drop its heading
                continue
            has_status = hdr[-1].lower() == "status"
            t = ['<div class="tw"><table><thead><tr>']
            for k, h in enumerate(hdr):
                cls = "c0" if k == 0 else ("cs" if has_status and k == len(hdr) - 1 else "")
                t.append(f'<th class="{cls}">{inl(h)}</th>')
            t.append("</tr></thead><tbody>")
            for r in rows:
                r = (r + [""] * len(hdr))[: len(hdr)]
                st = r[-1] if has_status else ""
                t.append(f'<tr data-s="s{used.get(st, 0)}">' if has_status else '<tr data-s="s0">')
                for k, c in enumerate(r):
                    hl = hdr[k].lower()
                    if k == 0:
                        t.append(f'<th scope="row" class="c0">{inl(c)}</th>')
                    elif has_status and k == len(r) - 1:
                        t.append(f'<td class="cs"><span class="pill s{used.get(st, 6)}">{inl(c)}</span></td>')
                    else:
                        extra = " cm" if hl.startswith("before") else (" cr" if re.search(r"\b(ref|source|requirement)", hl) else "")
                        t.append(f'<td class="{extra.strip()}" data-l="{html.escape(hdr[k])}">{inl(c)}</td>')
                t.append("</tr>")
            t.append("</tbody></table></div>")
            body.append("".join(t)); continue
        if re.match(r"^\d+\. ", l):
            items = []
            while i < len(lines) and re.match(r"^\d+\. ", lines[i]):
                items.append(re.sub(r"^\d+\. ", "", lines[i])); i += 1
            body.append("<ol>" + "".join(f"<li>{inl(x)}</li>" for x in items) + "</ol>"); continue
        if re.match(r"^[-*] ", l):
            items = []
            while i < len(lines) and re.match(r"^[-*] ", lines[i]):
                items.append(lines[i][2:]); i += 1
            body.append("<ul>" + "".join(f"<li>{inl(x)}</li>" for x in items) + "</ul>"); continue
        if not l.strip() or l.strip() == "---":
            i += 1; continue
        m = re.match(r"^(References|Sources):\s*(.*)", l)
        if m:
            label = "What the references mean" if m.group(1) == "References" else "Sources"
            body.append(f'<details class="refs"><summary>{label}</summary><p>{inl(m.group(2))}</p></details>'); i += 1; continue
        body.append(f"<p>{inl(l)}</p>"); i += 1

    chips = "".join(
        f'<button type="button" class="chip" id="f-s{used[n]}" data-f="s{used[n]}" aria-pressed="false" '
        f'title="{html.escape(meanings.get(n, ""))}"><span class="dot s{used[n]}"></span>'
        f'<span class="cn">{counts.get(n, 0)}</span><span>{html.escape(n)}</span></button>'
        for n in names
    )
    first = next((k for k, b in enumerate(body) if b.startswith("<h2")), len(body))
    toc = "".join(re.sub(r'<h2 id="([^"]+)">(.*)</h2>', r'<a href="#\1">\2</a>', b) for b in body if b.startswith("<h2"))
    return (template.replace("{{TITLE}}", html.escape(title or "Before and after"))
            .replace("{{EYEBROW}}", html.escape(eyebrow))
            .replace("{{INTRO}}", "".join(body[:first]))
            .replace("{{CHIPS}}", chips).replace("{{TOTAL}}", str(total))
            .replace("{{TOC}}", toc).replace("{{BODY}}", "".join(body[first:])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True)
    ap.add_argument("--html", required=True, nargs="+", help="one or more output paths (e.g. repo copy + scratchpad copy)")
    ap.add_argument("--template", default=os.path.join(HERE, "before_after_template.html"))
    a = ap.parse_args()
    lines = open(a.md, encoding="utf-8").read().splitlines()
    names, counts, total, changed = recount(lines)
    if changed:
        open(a.md, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    page = build(lines, names, counts, total, open(a.template, encoding="utf-8").read())
    for p in a.html:
        open(p, "w", encoding="utf-8").write(page)
    print(f"{total} rows · " + " · ".join(f"{n}: {counts.get(n, 0)}" for n in names) + (" · legend recounted" if changed else ""))


if __name__ == "__main__":
    main()
