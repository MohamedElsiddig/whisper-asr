"""P9 B4: POST /api/notes/{id}/export. A FAKE text model writes the summary; the PDF tool is faked (offline checks below)."""
import copy
import os
import re
from urllib.parse import unquote

import pytest

from test_notes_summary import GOOD, SEGS, model, note_for, write
from test_speakers import seed
from whisper_app import notes_export
from whisper_app.docs_gen import render


@pytest.fixture
async def h(make_harness):
    return await make_harness()


async def export(h, nid, fmt="md", parts=("notes", "summary", "transcript", "timestamps"), **kw):
    return await h.client.post(f"/api/notes/{nid}/export", json={"format": fmt, "parts": list(parts), **kw})


async def full_note(h, wav, title="Budget review", body="My own notes\n\nsecond paragraph"):
    model(h, GOOD)
    nid, jid = await note_for(h, wav)
    await h.client.patch(f"/api/notes/{nid}", json={"title": title, "body": body})
    await write(h, nid)
    return nid, jid


@pytest.fixture
def pdf_calls(monkeypatch):
    """The PDF tool is faked: it records the HTML it was given and writes a tiny PDF."""
    calls = []

    async def fake(chromium, html_path, pdf_path, timeout=120):
        calls.append(open(html_path, encoding="utf-8").read())
        open(pdf_path, "wb").write(b"%PDF-1.4 fake")

    monkeypatch.setattr(notes_export, "html_to_pdf", fake)
    return calls


# ---------------------------------------------------------------- formats and parts
async def test_markdown_all_parts(h, wav):
    nid, _ = await full_note(h, wav)
    r = await export(h, nid)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/markdown")
    t = r.text
    assert t.startswith("# Budget review") and "## Your notes" in t and "My own notes" in t and "second paragraph" in t
    assert "## AI summary" in t and "A budget meeting." in t and "- Send the numbers (Sam)" in t
    assert "## Transcript" in t and "[00:05] Sam will send the 3 numbers by Friday" in t
    assert "### Part" not in t                                                # one part: no part headings


async def test_each_part_alone_and_timestamps_toggle(h, wav):
    nid, _ = await full_note(h, wav)
    only = (await export(h, nid, parts=["notes"])).text
    assert "My own notes" in only and "AI summary" not in only and "Transcript" not in only
    summ = (await export(h, nid, parts=["summary"])).text
    assert "A budget meeting." in summ and "Your notes" not in summ and "Transcript" not in summ
    plain = (await export(h, nid, parts=["transcript"])).text
    assert "Sam will send the 3 numbers by Friday" in plain and "[00:05]" not in plain
    stamped = (await export(h, nid, parts=["transcript", "timestamps"])).text
    assert "[00:05] Sam will send" in stamped
    assert "Sam will send" not in (await export(h, nid, parts=["notes", "timestamps"])).text   # timestamps need the transcript


async def test_html_is_self_contained_escaped_and_csp(h, wav):
    nid, _ = await full_note(h, wav, title="<b>x</b> & co", body="hi <script>alert(1)</script> <img src=http://evil/x>")
    r = await export(h, nid, "html")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    t = r.text
    assert "<script" not in t and "<img" not in t and "&lt;script&gt;alert(1)&lt;/script&gt;" in t
    assert "&lt;b&gt;x&lt;/b&gt; &amp; co" in t and "<h1" in t
    assert "default-src 'none'" in t and "http://" not in t.replace("http://www.w3.org", "").replace("http://evil", "")
    assert re.search(r"https?://(?!evil)", t) is None                         # nothing external to fetch


async def test_html_escapes_summary_and_transcript(h, wav):
    evil = "<script>alert(9)</script>"
    segs = [{"start": 0.0, "end": 3.0, "text": f"say {evil}"}]
    model(h, dict(GOOD, purpose=f"P {evil}", next_steps=[], discussion=[]))
    nid, _ = await note_for(h, wav, segs)
    await write(h, nid)
    t = (await export(h, nid, "html")).text
    assert "<script" not in t and t.count("&lt;script&gt;alert(9)&lt;/script&gt;") == 2


async def test_pdf_is_offline_and_gets_the_csp_html(h, wav, pdf_calls):
    nid, _ = await full_note(h, wav, body="note <script>x</script>")
    r = await export(h, nid, "pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    assert len(pdf_calls) == 1 and "default-src 'none'" in pdf_calls[0] and "<script" not in pdf_calls[0]


async def test_the_pdf_tool_runs_without_javascript_or_network(monkeypatch, tmp_path):
    seen = {}

    async def spawn(*args, **kw):
        seen["args"] = args
        raise FileNotFoundError

    monkeypatch.setattr(render.asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(render.PdfError):
        await render.html_to_pdf("/usr/bin/chromium", str(tmp_path / "a.html"), str(tmp_path / "a.pdf"))
    assert "--disable-javascript" in seen["args"] and "--disable-background-networking" in seen["args"]
    assert seen["args"][-1].startswith("file://")                              # a local file, never a URL


async def test_pdf_failure_is_502_and_html_still_works(h, wav, monkeypatch):
    async def boom(*a, **k):
        raise render.PdfError("no chromium")

    monkeypatch.setattr(notes_export, "html_to_pdf", boom)
    nid, _ = await full_note(h, wav)
    r = await export(h, nid, "pdf")
    assert r.status_code == 502 and r.json()["code"] == "pdf_failed"
    assert (await export(h, nid, "html")).status_code == 200 and (await export(h, nid, "md")).status_code == 200


# ---------------------------------------------------------------- refusals
async def test_refusals(h, wav):
    nid, _ = await full_note(h, wav)
    r = await export(h, nid, parts=[])
    assert (r.status_code, r.json()["code"]) == (422, "no_part")
    blank, _ = await note_for(h, wav)
    await h.client.patch(f"/api/notes/{blank}", json={"title": "t", "body": ""})
    r = await export(h, blank, parts=["notes"])                                # nothing in the chosen part
    assert (r.status_code, r.json()["code"]) == (422, "no_part")
    assert (await export(h, "01NOPE")).status_code == 404
    assert (await h.client.post(f"/api/notes/{nid}/export", json={"format": "docx", "parts": ["notes"]})).status_code == 422
    assert (await h.client.post(f"/api/notes/{nid}/export", json={"format": "md", "parts": ["audio"]})).status_code == 422
    await h.client.delete(f"/api/notes/{nid}")
    r = await export(h, nid)
    assert (r.status_code, r.json()["code"]) == (409, "note_in_trash")


async def test_over_25mb_is_413(h, wav, monkeypatch):
    nid, _ = await full_note(h, wav)
    monkeypatch.setattr(notes_export, "MAX_BYTES", 10)
    for fmt in ("md", "html"):
        r = await export(h, nid, fmt)
        assert (r.status_code, r.json()["code"]) == (413, "too_long")


async def test_over_25mb_pdf_is_413(h, wav, monkeypatch):
    async def big(chromium, html_path, pdf_path, timeout=120):
        open(pdf_path, "wb").write(b"x" * 300_000)

    monkeypatch.setattr(notes_export, "html_to_pdf", big)
    nid, _ = await full_note(h, wav)
    monkeypatch.setattr(notes_export, "MAX_BYTES", 250_000)                    # the HTML fits, the "PDF" is bigger
    r = await export(h, nid, "pdf", parts=["notes"])
    assert r.status_code == 413 and r.json()["code"] == "too_long"


async def test_cross_origin_refused(h, wav):
    nid, _ = await full_note(h, wav)
    r = await h.client.post(f"/api/notes/{nid}/export", json={"format": "md", "parts": ["notes"]},
                            headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


# ---------------------------------------------------------------- file names
def disposition(r):
    cd = r.headers["content-disposition"]
    ascii_name = re.search(r'filename="([^"]*)"', cd).group(1)
    return cd, ascii_name, unquote(re.search(r"filename\*=UTF-8''(\S+)", cd).group(1))


async def test_arabic_title_filename_round_trip(h, wav):
    nid, _ = await full_note(h, wav, title="اجتماع الميزانية")
    r = await export(h, nid)
    cd, ascii_name, utf = disposition(r)
    assert cd.startswith("attachment;") and r.headers["x-content-type-options"] == "nosniff"
    assert ascii_name.isascii() and ascii_name.endswith(".md")
    assert re.fullmatch(r"اجتماع الميزانية-\d{4}-\d\d-\d\d\.md", utf)
    assert "اجتماع" in r.text                                                  # and the body keeps the Arabic


@pytest.mark.parametrize("title", ["../../etc/passwd", "..\\..\\windows\\x", "a/b\\c:d*e?f\"g<h>i|j", "..", "\x00\r\nSet-Cookie: x=1",
                                   '"; filename="evil.sh', "." * 5, "   ", "x" * 300])
async def test_titles_cannot_escape_the_file_name(h, wav, title):
    nid, _ = await full_note(h, wav, title=title)
    r = await export(h, nid, "html")
    assert r.status_code == 200
    cd, ascii_name, utf = disposition(r)
    for name in (ascii_name, utf):
        assert not re.search(r'[/\\:*?"<>|\x00-\x1f]', name) and ".." not in name and not name.startswith(".")
        assert len(name) <= 100 + len("-2026-11-16.html")
    assert "\n" not in cd and "\r" not in cd \
        and re.fullmatch(r"attachment; filename=\"[^\"]*\"; filename\*=UTF-8''[A-Za-z0-9%_.~-]+", cd)


def test_file_stem():
    assert notes_export.file_stem("../../x") == "x" and notes_export.file_stem("") == "note"
    assert notes_export.file_stem("a..b") == "a.b" and notes_export.file_stem(".hidden") == "hidden"


# ---------------------------------------------------------------- save_copy
async def test_save_copy_writes_under_output_dir_and_suffixes_collisions(h, wav):
    nid, _ = await full_note(h, wav, title="../../escape")
    out = h.svc.docs.output_dir
    first = await export(h, nid, save_copy=True)
    second = await export(h, nid, save_copy=True)
    third = await export(h, nid, save_copy=True)
    assert first.status_code == second.status_code == third.status_code == 200
    names = sorted(os.listdir(out))
    stem = re.sub(r"\.md$", "", disposition(first)[2])
    assert names == sorted([f"{stem}.md", f"{stem} (2).md", f"{stem} (3).md"])
    assert all(open(os.path.join(out, n), "rb").read() == first.content for n in names)
    assert not os.path.exists(os.path.join(os.path.dirname(out), "escape.md"))
    await export(h, nid)                                                       # no save_copy: nothing new on disk
    assert len(os.listdir(out)) == 3


async def test_save_copy_never_overwrites_and_reports_an_unwritable_folder(h, wav, monkeypatch):
    nid, _ = await full_note(h, wav)
    out = h.svc.docs.output_dir
    os.makedirs(out, exist_ok=True)
    r = await export(h, nid, save_copy=True)
    name = os.listdir(out)[0]
    open(os.path.join(out, name), "w").write("mine")
    await export(h, nid, save_copy=True)
    assert open(os.path.join(out, name)).read() == "mine" and len(os.listdir(out)) == 2
    monkeypatch.setattr(h.svc.docs, "output_dir", "/proc/nope/out")
    r = await export(h, nid, save_copy=True)
    assert r.status_code == 500 and r.json()["code"] == "copy_failed"


# ---------------------------------------------------------------- parts of a note
async def test_multi_part_note_has_part_headings_in_order(h, wav):
    model(h, GOOD)
    nid, jid = await note_for(h, wav)
    segs2 = [{"start": 1.0, "end": 3.0, "text": "second recording line"}]
    jid2 = seed(h, wav, copy.deepcopy(segs2))
    h.svc.db.execute("INSERT INTO note_sources(note_id, job_id, position, added_at) VALUES(?,?,1,'2026-11-12T00:00:00Z')",
                     (nid, jid2))
    t = (await export(h, nid, parts=["transcript", "timestamps"])).text
    p1, p2 = t.index("### Part 1 · "), t.index("### Part 2 · ")
    assert p1 < t.index("Welcome everyone") < p2 < t.index("[00:01] second recording line")
    page = (await export(h, nid, "html", parts=["transcript"])).text
    assert '<h3 dir="auto">Part 2 · ' in page


async def test_speaker_names_and_cleanup_use_the_stored_transcript(h, wav):
    segs = [{"start": 0.0, "end": 3.0, "text": "hello there", "speaker": "you"},
            {"start": 3.0, "end": 6.0, "text": "hi", "speaker": "others"}]
    model(h, GOOD)
    nid, _ = await note_for(h, wav, segs, channels=2)
    t = (await export(h, nid, parts=["transcript", "timestamps"])).text
    assert "[00:00] You: hello there" in t and "[00:03] Others: hi" in t


# ---------------------------------------------------------------- formatted notes (parity with the editor's mdToHtml)
MD_CASES = [   # the editor's subset, in the Python port's wrapper (dir="auto")
    ("## Plan\n\nhello **bold** and *it* and `c`",
     '<h3 dir="auto">Plan</h3><p dir="auto">hello <b>bold</b> and <i>it</i> and <code>c</code></p>'),
    ("- a\n- b\n\n1. x\n2) y", '<ul><li dir="auto">a</li><li dir="auto">b</li></ul><ol><li dir="auto">x</li><li dir="auto">y</li></ol>'),
    ("- [ ] todo\n- [x] done", '<ul class="ck"><li dir="auto">☐ todo</li><li dir="auto">☑ done</li></ul>'),
    ("[site](https://a.example/x?q=1&r=2) [m](MAILTO:a@b.c)",
     '<p dir="auto"><a href="https://a.example/x?q=1&amp;r=2">site</a> <a href="MAILTO:a@b.c">m</a></p>'),
    ("line one\nline two", '<p dir="auto">line one<br>line two</p>'),
    ("5 * 3 and 2 * 4", '<p dir="auto">5 * 3 and 2 * 4</p>'),
]


@pytest.mark.parametrize("md,expected", MD_CASES)
def test_md_to_html_matches_the_editor(md, expected):
    assert notes_export.md_to_html(md) == expected


@pytest.mark.parametrize("md", ["<script>alert(1)</script>", "[x](javascript:alert(1))", "[x](JaVaScRiPt:alert(1))",
                                '[x](https://a.example/"onmouseover="alert(1))', "[x](data:text/html;base64,AAAA)",
                                '**<img src=x onerror=alert(1)>**', '"onmouseover="x', "[x](vbscript:y)"])
def test_md_to_html_is_safe(md):
    out = notes_export.md_to_html(md)
    assert "<script" not in out and "<img" not in out and '"onmouseover' not in out
    assert "<" not in re.sub(r"</?(p|b|i|a|code)\b[^<>]*>", "", out)            # no raw "<" from the input
    assert all(re.match(r"(https?:|mailto:)", u, re.I) for u in re.findall(r'href="([^"]*)"', out))


async def test_formatted_notes_in_the_exports(h, wav):
    body = "## Plan\n\n- [x] ship **now**\n- [ ] [docs](javascript:x)"
    nid, _ = await full_note(h, wav, body=body)
    assert body in (await export(h, nid, "md", parts=["notes"])).text
    page = (await export(h, nid, "html", parts=["notes"])).text
    assert '<h3 dir="auto">Plan</h3>' in page and "☑ ship <b>now</b>" in page and "href=" not in page
    assert "<style>" in page and "default-src 'none'" in page


# ---------------------------------------------------------------- review fixes
async def test_summary_times_only_with_timestamps_and_part_numbers(h, wav):
    nid, _ = await full_note(h, wav)
    plain = (await export(h, nid, parts=["summary"])).text
    assert "(Sam)" in plain and "[00:05]" not in plain
    assert "- Send the numbers (Sam) [00:05]" in (await export(h, nid, parts=["summary", "transcript", "timestamps"])).text
    jid2 = seed(h, wav, copy.deepcopy(SEGS))
    h.svc.db.execute("INSERT INTO note_sources(note_id, job_id, position, added_at) VALUES(?,?,1,'2026-11-12T00:00:00Z')",
                     (nid, jid2))
    assert "(Sam) [P1 00:05]" in (await export(h, nid, parts=["summary", "transcript", "timestamps"])).text


async def test_markdown_does_not_turn_our_text_into_markup(h, wav):
    segs = [{"start": 0.0, "end": 3.0, "text": "# not a heading"}, {"start": 3.0, "end": 5.0, "text": "- not a bullet"},
            {"start": 5.0, "end": 7.0, "text": "1. not a list"}]
    model(h, dict(GOOD, subjects=["# sneaky"], next_steps=[], discussion=[]))
    nid, _ = await note_for(h, wav, segs)
    await write(h, nid)
    t = (await export(h, nid, parts=["summary", "transcript"])).text
    assert "\n\\# not a heading\n" in t and "\n\\- not a bullet\n" in t and "\n1\\. not a list" in t and "- \\# sneaky" in t
    assert "\n# not a heading" not in t and "\n- not a bullet" not in t and "\n1. not" not in t


async def test_filtered_lines_are_not_exported(h, wav):
    nid, jid = await note_for(h, wav)
    h.svc.db.execute("UPDATE segments SET filtered=1 WHERE job_id=? AND idx=2", (jid,))
    t = (await export(h, nid, parts=["transcript"])).text
    assert "PWNED" not in t and "Welcome everyone" in t


async def test_summary_lang_picks_the_stored_summary(h, wav):
    nid, _ = await full_note(h, wav)
    assert (await export(h, nid, parts=["summary"], summary_lang="en")).status_code == 422     # no English one written
    assert (await export(h, nid, parts=["summary"], summary_lang="auto")).status_code == 200
    assert (await export(h, nid, parts=["summary"], summary_lang="fr")).status_code == 422


def test_file_stem_strips_invisible_controls_and_caps_bytes():
    assert notes_export.file_stem("a‮exe.txt​b c") == "aexe.txtbc"       # bidi override, ZWSP, LS
    arabic = notes_export.file_stem("ع" * 100)
    assert len(arabic.encode()) <= 200 and arabic and set(arabic) == {"ع"}


def test_a_failed_copy_write_leaves_no_partial_file(tmp_path, monkeypatch):
    real = open

    class Bad:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def write(self, data):
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(notes_export, "open", lambda p, m: Bad(real(p, m)), raising=False)
    with pytest.raises(OSError):
        notes_export.save_copy(str(tmp_path), "n.md", b"data")
    assert os.listdir(tmp_path) == []


async def test_arabic_summary_has_arabic_headings_right_to_left(h, wav):
    model(h, dict(GOOD, purpose="اجتماع لمناقشة الميزانية", subjects=["الميزانية"], outcomes=["اعتماد الخطة"],
                  next_steps=[{"text": "إرسال الأرقام", "owner": None, "ref": None}],
                  discussion=[{"text": "مناقشة الأرقام", "ref": None}]))
    nid, jid = await note_for(h, wav, [{"start": 0.0, "end": 5.0, "text": "نناقش الميزانية اليوم ونعتمد الخطة"}])
    h.svc.store.update(jid, language_detected="ar")
    await write(h, nid)
    md = (await export(h, nid, parts=["summary", "transcript"])).text
    for head in ("## ملخّص بالذكاء الاصطناعي", "### المواضيع الرئيسية", "### النتائج والقرارات",
                 "### الخطوات التالية", "### النقاش", "## النص المفرّغ"):
        assert head in md
    assert "Subjects" not in md and "AI summary" not in md
    page = (await export(h, nid, fmt="html", parts=["summary"])).text
    assert '<html lang="ar" dir="rtl">' in page and "<h2>ملخّص بالذكاء الاصطناعي</h2>" in page
    other = (await export(h, nid, fmt="html", parts=["transcript"])).text      # no summary: as before
    assert '<html lang="en">' in other and "<h2>Transcript</h2>" in other
