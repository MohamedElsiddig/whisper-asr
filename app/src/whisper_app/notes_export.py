"""P9 B4: POST /api/notes/{id}/export: a note as HTML / PDF / Markdown (docs/API-CONTRACT.md "Email and export").

Every user string is escaped by `html.escape` as it is written (nothing is sanitised after the fact), the HTML carries a
`default-src 'none'` CSP so the PDF render cannot fetch anything, and audio is never an option.
"""
import asyncio
import html
import os
import re
import tempfile
import unicodedata
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import StrictBool

from .dictation_cleanup import arabic_share
from .docs_gen.render import PdfError, html_to_pdf, wrap
from .exports import _who, content_disposition, ts_short
from .notes import NoteError
from .notes_api import NO_STORE, _body, _err, _guard, _Strict

MAX_BYTES = 25 * 1024 * 1024
TYPES = {"html": "text/html; charset=utf-8", "pdf": "application/pdf", "md": "text/markdown; charset=utf-8"}
_BAD_NAME = re.compile(r'[/\\:*?"<>|]')
_SAFE_URL = re.compile(r"^(https?:|mailto:)", re.I)       # same rule as the editor's mdToHtml
_CSP = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
Block = tuple[str, object]          # ("h3", str) | ("p", str) | ("ul", [str]) | ("md", the owner's own Markdown)


class ExportBody(_Strict):
    format: Literal["html", "pdf", "md"]
    parts: list[Literal["notes", "summary", "transcript", "timestamps"]]
    save_copy: StrictBool = False
    summary_lang: Literal["auto", "en"] = "auto"     # which stored summary: the note's own, or the English one


def file_stem(title: str) -> str:
    """The title as a safe file stem: no control characters or separators, no `..`, no leading dot, at most 100."""
    s = "".join(c for c in title if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp"))   # incl. bidi overrides
    s = re.sub(r"\.{2,}", ".", _BAD_NAME.sub("", s))
    s = " ".join(s.split())[:100].encode()[:200].decode(errors="ignore")
    return s.strip(" .") or "note"


# The same Arabic words as the console's summary headings (web/src/components/NoteSummary.tsx HEAD).
_AR_SUMMARY = "ملخّص بالذكاء الاصطناعي"
_AR = {"AI summary": _AR_SUMMARY, "Subjects": "المواضيع الرئيسية", "Outcomes": "النتائج والقرارات",
       "Next steps": "الخطوات التالية", "Discussion": "النقاش", "Your notes": "ملاحظاتك", "Transcript": "النص المفرّغ",
       "Part": "الجزء"}


def _is_arabic(d: dict) -> bool:
    """A summary is stored without its language; one written in Arabic is mostly Arabic letters (notes_ai `_finish`)."""
    return arabic_share(" ".join([d["purpose"], *d["subjects"], *d["outcomes"],
                                  *(i["text"] for i in d["next_steps"] + d["discussion"])])) >= 0.5


def _summary_blocks(d: dict, stamps: bool, nums: dict[str, int]) -> list[Block]:
    def at(i: dict) -> str:                       # `[00:05]`, or `[P2 00:05]` in a note with several parts
        if not stamps or i.get("t") is None:
            return ""
        part = "P%d " % nums[i["job_id"]] if len(nums) > 1 and i.get("job_id") in nums else ""
        return f" [{part}{ts_short(i['t'])}]"

    out: list[Block] = []
    if d["purpose"]:
        out.append(("p", d["purpose"]))
    for head, items in (("Subjects", d["subjects"]), ("Outcomes", d["outcomes"]),
                        ("Next steps", [i["text"] + (f" ({i['owner']})" if i.get("owner") else "") + at(i) for i in d["next_steps"]]),
                        ("Discussion", [i["text"] + at(i) for i in d["discussion"]])):
        if items:
            out += [("h3", head), ("ul", items)]
    return out


def _transcript_blocks(store, parts: list[dict], stamps: bool, ar: bool = False) -> list[Block]:
    out: list[Block] = []
    for p in parts:
        if len(parts) > 1:
            out.append(("h3", f"{_AR['Part'] if ar else 'Part'} {p['n']} · {p['created_at'][:10]}"))
        for s in store.segments(p["id"]):
            if s["text"].strip():
                out.append(("p", (f"[{ts_short(s['start'])}] " if stamps else "") + _who(s) + s["text"].strip()))
    return out


def sections(notes, store, note_id: str, wanted: list[str], summary_lang: str = "auto") -> tuple[str, list[tuple[str, list[Block]]]]:
    """(title, [(heading, blocks)]) for the parts asked for that the note actually has."""
    row = notes._live(note_id)                     # 404 note_not_found, 409 note_in_trash
    out: list[tuple[str, list[Block]]] = []
    parts = notes._parts([note_id])[note_id]
    if "notes" in wanted and row["body"].strip():
        out.append(("Your notes", [("md", row["body"])]))
    d = notes.ai.detail(note_id, summary_lang) if notes.ai and "summary" in wanted else None
    if d and d["status"] == "done" and (
            blocks := _summary_blocks(d, "timestamps" in wanted, {p["id"]: p["n"] for p in parts})):
        out.append(("AI summary", blocks))
    ar = summary_lang == "auto" and any(h == "AI summary" for h, _ in out) and _is_arabic(d)
    if "transcript" in wanted:       # store.segments leaves out the filtered (echo / hallucination) lines
        if blocks := _transcript_blocks(store, parts, "timestamps" in wanted, ar):
            out.append(("Transcript", blocks))
    if not out:
        raise NoteError(422, "no_part", "none of the chosen parts has anything to export")
    if ar:                                          # the fixed headings; `to_html` turns the page right-to-left
        out = [(_AR[h], [(k, _AR.get(v, v) if k == "h3" else v) for k, v in blocks]) for h, blocks in out]
    return " ".join(row["title"].split()) or "Untitled note", out


def _md_text(t: str) -> str:
    """Our own text (transcript, summary) as plain Markdown text: a leading `#`, `-`, `1.` is not markup."""
    t = " ".join(t.split())
    return re.sub(r"^([#>+*-]|\d+(?=[.)]))", lambda m: m[1] + "\\" if m[1][0].isdigit() else "\\" + m[1], t)


def to_markdown(title: str, secs) -> str:
    lines = [f"# {title}", ""]
    for head, blocks in secs:
        lines += [f"## {head}", ""]
        for kind, v in blocks:
            lines += ([f"### {v}", ""] if kind == "h3" else [*(f"- {_md_text(i)}" for i in v), ""] if kind == "ul"
                      else [v.strip(), ""] if kind == "md" else [_md_text(v), ""])
    return "\n".join(lines)


def _inl(s: str) -> str:
    """The editor's `inl` (NoteEditor.tsx): escape first, then `code`, [link](url), **bold**, *italic*."""
    s = html.escape(s, quote=True)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{m[2]}">{m[1]}</a>' if _SAFE_URL.match(m[2]) else m[0], s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(^|[^*])\*([^*\s][^*]*)\*", r"\1<i>\2</i>", s)


def md_to_html(md: str) -> str:
    """The editor's `mdToHtml` subset: headings, bullet / numbered / checklist items, paragraphs; all else plain text."""
    out: list[str] = []
    kind: str | None = None
    para: list[str] = []

    def end(keep: str | None = None, flush: bool = True) -> None:
        nonlocal kind, para
        if para and flush:
            out.append('<p dir="auto">' + "<br>".join(_inl(x) for x in para) + "</p>")
            para = []
        if kind and kind != keep:
            out.append("</ol>" if kind == "ol" else "</ul>")
            kind = None

    def item(k: str, text: str) -> None:
        nonlocal kind
        end(k)
        if kind != k:
            out.append("<ol>" if k == "ol" else '<ul class="ck">' if k == "ck" else "<ul>")
            kind = k
        out.append(f'<li dir="auto">{text}</li>')

    for line in md.replace("\r", "").split("\n"):
        if not line.strip():
            end()
        elif m := re.match(r"^#{1,6}\s+(.*)$", line):
            end()
            out.append(f'<h3 dir="auto">{_inl(m[1])}</h3>')
        elif m := re.match(r"^\s*[-*]\s+\[([ xX])\]\s?(.*)$", line):
            item("ck", ("☐ " if m[1] == " " else "☑ ") + _inl(m[2]))
        elif m := re.match(r"^\s*[-*]\s+(.*)$", line):
            item("ul", _inl(m[1]))
        elif m := re.match(r"^\s*\d+[.)]\s+(.*)$", line):
            item("ol", _inl(m[1]))
        else:
            end(flush=False)                      # a list ends, a paragraph carries on over its lines
            para.append(line)
    end()
    return "".join(out)


_STYLE = "<style>ul.ck{list-style:none;padding-left:1em}code{font-family:monospace;background:#eee;padding:0 .2em}</style>"


def to_html(title: str, secs, when: datetime) -> str:
    e = html.escape
    parts = [f'<h1 dir="auto">{e(title)}</h1>']
    for head, blocks in secs:
        parts.append(f"<h2>{e(head)}</h2>")
        for kind, v in blocks:
            parts.append(f'<h3 dir="auto">{e(v)}</h3>' if kind == "h3"
                         else "<ul>" + "".join(f'<li dir="auto">{e(i)}</li>' for i in v) + "</ul>" if kind == "ul"
                         else md_to_html(v) if kind == "md"
                         else f'<p dir="auto">{e(v)}</p>')
    lang = "ar" if any(head == _AR_SUMMARY for head, _ in secs) else "en"
    doc = wrap("srs", "\n".join(parts), title=title, date=when, doc_type="notes", lang=lang)
    return doc.replace("<head>", "<head>" + _CSP, 1).replace("</head>", _STYLE + "</head>", 1)


def save_copy(output_dir: str, name: str, data: bytes) -> str:
    """Write under OUTPUT_DIR only; a taken name gets ` (2)`, ` (3)`… (exclusive create, so nothing is overwritten)."""
    os.makedirs(output_dir, exist_ok=True)
    stem, ext = os.path.splitext(name)
    for n in range(1, 1000):
        path = os.path.join(output_dir, name if n == 1 else f"{stem} ({n}){ext}")
        try:
            with open(path, "xb") as f:
                try:
                    f.write(data)
                except OSError:                   # a half-written copy is worse than none
                    os.unlink(path)
                    raise
            return os.path.basename(path)
        except FileExistsError:
            continue
    raise NoteError(500, "copy_failed", "could not find a free file name in the output folder")


async def render(docs, fmt: str, title: str, secs) -> bytes:
    if fmt == "md":
        data = to_markdown(title, secs).encode()
    else:
        data = to_html(title, secs, datetime.now().astimezone()).encode()
    if len(data) > MAX_BYTES:
        raise NoteError(413, "too_long", "the export would be over 25 MB")
    if fmt != "pdf":
        return data
    with tempfile.TemporaryDirectory(prefix="note-export-") as tmp:
        src, dst = os.path.join(tmp, "note.html"), os.path.join(tmp, "note.pdf")
        with open(src, "wb") as f:
            f.write(data)
        try:
            await html_to_pdf(docs.chromium, src, dst)
        except PdfError as e:
            raise NoteError(502, "pdf_failed", f"the PDF could not be made: {e}") from e
        if os.path.getsize(dst) > MAX_BYTES:
            raise NoteError(413, "too_long", "the export would be over 25 MB")
        with open(dst, "rb") as f:
            return f.read()


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api")

    @r.post("/notes/{note_id}/export")
    async def note_export(request: Request, note_id: str):
        svc = request.app.state.services
        try:
            _guard(request)
            body = await _body(request, ExportBody)
            if not body["parts"]:
                raise NoteError(422, "no_part", "pick at least one part to export")
            title, secs = await asyncio.to_thread(sections, svc.notes, svc.store, note_id, body["parts"],
                                              body.get("summary_lang", "auto"))
            data = await render(svc.docs, body["format"], title, secs)
            name = f"{file_stem(title)}-{datetime.now().astimezone():%Y-%m-%d}.{body['format']}"
            if body.get("save_copy"):
                await asyncio.to_thread(save_copy, svc.docs.output_dir, name, data)
        except NoteError as e:
            return _err(e)
        except OSError as e:                      # the copy could not be written: say so, do not lose it silently
            return _err(NoteError(500, "copy_failed", f"could not save the copy: {e.strerror or e}"))
        return Response(data, media_type=TYPES[body["format"]], headers={
            **NO_STORE, "Content-Disposition": content_disposition(name), "X-Content-Type-Options": "nosniff"})

    return r
