"""P5 S7 QA: adversarial files, apply atomicity, cross-job isolation, auth. Invented names only; no network."""
import io
import zipfile

import httpx
import pytest

from whisper_app.meetings import MeetingError
from whisper_app.transcript_import import MAX_ENTRIES, parse_file

from test_p5_transcript_import import TXT, VTT, WHO, attendee, docx, seed, upload


def codes(name, data):
    with pytest.raises(MeetingError) as e:
        parse_file(name, data)
    return e.value.status, e.value.code


# ---------------------------------------------------------------- parsers
def test_vtt_bom_crlf_and_cr_only():
    v = "﻿WEBVTT\r\n\r\n00:00:01.000 --> 00:00:03.000\r\n<v Alex Example>hello there</v>\r\n\r\n"
    assert parse_file("a.vtt", v.encode("utf-8"))[0]["name"] == "Alex Example"
    assert parse_file("a.vtt", v.replace("\r\n", "\r").encode())[0]["text"] == "hello there"
    assert parse_file("a.txt", ("﻿" + TXT.replace("\n", "\r\n")).encode())[0]["name"] == "Alex Example"


def test_utf16_text_is_unreadable_not_a_crash():
    assert codes("a.txt", "0:00:01\nAlex Example: hi".encode("utf-16")) == (422, "unreadable")
    assert codes("a.vtt", VTT.encode("utf-16-le"))[0] == 422          # BOM-less ASCII UTF-16 is NULs: no_names


def test_vtt_class_voice_tag_overlapping_cues_and_odd_times():
    v = ("WEBVTT\n\n00:00:01.000 --> 00:00:09.000\n<v.loud Alex Example>one two three</v>\n\n"
         "00:00:02.000 --> 00:00:04.000\n<v Sam Sample>four five</v>\n\n"
         "00:00:08.000 --> 00:00:03.000\n<v Sam Sample>end before start</v>\n\n"      # reversed cue
         "-00:00:05.000 --> 00:00:06.000\n<v Riley Test>negative</v>\n")             # not a valid time: skipped
    e = parse_file("a.vtt", v.encode())
    assert [x["name"] for x in e]== ["Alex Example", "Sam Sample", "Riley Test", "Sam Sample"]     # a leading "-" is ignored (cue read as 5 s)
    assert e[0]["text"] == "one two three" and len(e) == 4


def test_vtt_name_with_html_and_control_chars_is_a_plain_string():
    v = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v Alex\x07 \x1b[31mExample>hi</v>\n"
    e = parse_file("a.vtt", v.encode())
    assert e and all(c.isprintable() or c == " " for c in e[0]["name"]), repr(e[0]["name"])


def test_very_long_name_is_capped_at_80():
    e = parse_file("a.vtt", f"WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v {'A' * 5000}>hi</v>\n".encode())
    assert len(e[0]["name"]) == 80


def test_a_spoken_line_ending_in_a_time_is_not_a_new_speaker():
    t = "0:00:05\nAlex Example: shall we meet\nsame time tomorrow at 10:30\n0:00:09\nSam Sample: ok"
    assert [x["name"] for x in parse_file("a.txt", t.encode())] == ["Alex Example", "Sam Sample"]


def test_20001_entries_is_too_many_and_20000_is_fine():
    mk = lambda n: "\n".join(f"{i // 3600}:{i // 60 % 60:02}:{i % 60:02}\nAlex Example: w{i}" for i in range(n)).encode()
    assert codes("a.txt", mk(MAX_ENTRIES + 1)) == (422, "too_many")
    assert len(parse_file("a.txt", mk(MAX_ENTRIES))) == MAX_ENTRIES


def test_docx_zip_bomb_and_missing_document_and_empty_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"<w:p>" + b"A" * (41 << 20))
    assert len(buf.getvalue()) < (1 << 20)
    assert codes("a.docx", buf.getvalue()) == (422, "unreadable")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("other.xml", "x")
    assert codes("a.docx", buf.getvalue()) == (422, "unreadable")


def test_docx_entities_tabs_and_garbage_xml():
    xml = ('<w:body><w:p><w:r><w:t>Alex Example</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>0:00:05</w:t></w:r></w:p>'
           '<w:p><w:r><w:t xml:space="preserve">fish &amp; chips &lt;b&gt;</w:t></w:r></w:p><w:p><w:t>unterminated')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    e = parse_file("a.docx", buf.getvalue())
    assert e[0]["name"] == "Alex Example" and e[0]["text"] == "fish & chips <b>"


# ---------------------------------------------------------------- routes
async def pairs(h, jid):
    return {r["key"]: r["label"] for r in h.svc.db.all("SELECT key, label FROM job_speakers WHERE job_id=?", (jid,))}


async def test_apply_with_a_late_invalid_row_writes_nothing_for_every_failure_kind(h):
    jid = seed(h)
    await upload(h, jid)
    good = {"speaker_key": "spk_1", "name": "Alex Example"}
    for bad in ({"speaker_key": "spk_2", "name": "x" * 81}, {"speaker_key": "spk_2", "name": "\n\t "}):
        r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [good, bad]})
        assert r.status_code in (422,), r.text
        assert await pairs(h, jid) == {"spk_1": None, "spk_2": None, "spk_3": None, "spk_4": None}


async def test_apply_label_has_no_control_chars(h):
    jid = seed(h)
    await h.client.put(f"/api/jobs/{jid}/meeting", json={"title": "Sync"})
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply",
                            json={"mapping": [{"speaker_key": "spk_1", "name": "<b>Alex</b>\x07\r\n Example"}]})
    assert r.status_code == 200
    assert r.json()["applied"][0]["name"] == "<b>Alex</b> Example"          # HTML stays plain text; the UI escapes it
    assert h.svc.people.listing() == []


async def test_apply_attendee_of_another_meeting_is_refused_and_writes_nothing(h):
    a, b = seed(h), seed(h)
    att = await attendee(h, b, "Sam Sample")
    await upload(h, a)
    r = await h.client.post(f"/api/jobs/{a}/meeting/names/apply", json={"mapping": [
        {"speaker_key": "spk_1", "name": "Alex Example"}, {"speaker_key": "spk_2", "attendee_id": att["id"]}]})
    assert (r.status_code, r.json()["code"]) == (404, "attendee_not_found")
    assert (await pairs(h, a))["spk_1"] is None


async def test_apply_speaker_of_another_job_and_unknown_job(h):
    a, b = seed(h), seed(h, speakers=False)
    await h.client.put(f"/api/jobs/{b}/meeting", json={"title": "Sync"})
    r = await h.client.post(f"/api/jobs/{b}/meeting/names/apply", json={"mapping": [{"speaker_key": "spk_1", "name": "X"}]})
    assert r.status_code == 409
    r = await h.client.post("/api/jobs/missing/meeting/names/apply", json={"mapping": []})
    assert r.status_code == 404
    assert (await h.client.get("/api/jobs/missing/meeting/names")).status_code == 404


async def test_undo_round_trip_restores_labels_and_attendee_links(h):
    jid = seed(h)
    a = await attendee(h, jid, "Alex Example")
    await upload(h, jid)
    first = [{"speaker_key": "spk_1", "name": "Old Label"}]
    await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": first})
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [
        {"speaker_key": "spk_1", "attendee_id": a["id"]}, {"speaker_key": "spk_2", "name": "Sam Sample"}]})
    ap = r.json()["applied"]
    assert ap[0]["previous_label"] == "Old Label"
    await h.client.post(f"/api/jobs/{jid}/meeting/names/apply",
                        json={"mapping": [{"speaker_key": x["speaker_key"], "name": x["previous_label"]} for x in ap]})
    assert await pairs(h, jid) == {"spk_1": "Old Label", "spk_2": None, "spk_3": None, "spk_4": None}
    att = (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][0]
    assert att["speaker_key"] is None


async def test_reupload_replaces_entries_and_a_failed_reupload_keeps_the_old_ones(h):
    jid = seed(h)
    await upload(h, jid)
    one = b"WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v Alex Example>only this</v>\n"
    p = (await upload(h, jid, "n.vtt", one)).json()
    assert p["entries"] == 1 and p["names"] == ["Alex Example"]
    assert (await upload(h, jid, "n.vtt", b"WEBVTT\n")).status_code == 422
    assert (await h.client.get(f"/api/jobs/{jid}/meeting/names")).json()["entries"] == 1


async def test_names_after_a_speakers_rerun_use_the_current_speakers(h):
    jid = seed(h)
    await upload(h, jid)
    h.svc.db.execute("DELETE FROM job_speakers WHERE job_id=? AND key IN ('spk_3','spk_4')", (jid,))
    h.svc.db.execute("UPDATE segments SET speaker_key=NULL WHERE job_id=? AND speaker_key='spk_3'", (jid,))
    p = (await h.client.get(f"/api/jobs/{jid}/meeting/names")).json()
    assert [m["speaker_key"] for m in p["mapping"]] == ["spk_1", "spk_2"]
    h.svc.db.execute("DELETE FROM job_speakers WHERE job_id=?", (jid,))
    p = (await h.client.get(f"/api/jobs/{jid}/meeting/names")).json()
    assert p["mapping"] == [] and p["lines"]


async def test_filename_with_path_and_odd_extension_case(h):
    jid = seed(h)
    assert (await upload(h, jid, "../../etc/Call.VTT")).status_code == 200
    assert (await upload(h, jid, "x.vtt.exe")).status_code == 422


async def test_proposal_never_carries_emails(h):
    jid = seed(h)
    await h.client.put(f"/api/jobs/{jid}/meeting", json={"title": "Sync"})
    await h.client.post(f"/api/jobs/{jid}/meeting/attendees", json={"name": "Jordan Demo", "email": "jordan@example.com"})
    assert "example.com" not in (await upload(h, jid)).text
    assert "example.com" not in (await h.client.get(f"/api/jobs/{jid}/meeting/names")).text


async def test_huge_entry_text_is_capped_and_no_tmp_left(h):
    import os
    jid = seed(h)
    t = f"0:00:01\nAlex Example: {'word ' * 5000}"
    assert (await upload(h, jid, "a.txt", t.encode())).status_code == 200
    assert h.svc.db.one("SELECT MAX(LENGTH(text)) AS n FROM meeting_transcript_entries")["n"] <= 2000
    assert not [n for n in os.listdir(h.svc.tmp) if n.startswith(".upload-")]


async def test_new_routes_need_the_password_off_loopback_and_writes_refuse_cross_site(settings, make_harness):
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password("let-me-in-42")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                                 base_url="http://192.168.1.50:9000") as c:
        for m, p in (("POST", "transcript-file"), ("GET", "names"), ("POST", "names/apply")):
            r = await c.request(m, f"/api/jobs/x/meeting/{p}", headers={"Origin": "https://evil.example.com"} if m == "POST" else None)
            assert r.status_code in (401, 403, 429), (p, r.status_code)
            assert r.status_code != 404


# ---------------------------------------------------------------- review fixes: linear parsing, no emails
def test_unclosed_paragraph_docx_and_long_entry_are_fast():
    import time
    from whisper_app.transcript_import import MAX_XML_BYTES, docx_lines
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"<w:p>" * (MAX_XML_BYTES // 5))
    t = time.monotonic()
    docx_lines(buf.getvalue())
    txt = ("0:00:01 Alex Example\n" + "word " * 5 + "\n") + "more text here\n" * 600_000
    parse_file("a.txt", txt.encode())
    assert time.monotonic() - t < 1.5


def test_docx_tab_and_break_still_separate_words():
    from whisper_app.transcript_import import docx_lines
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c &amp; d</w:t></w:r></w:p>")
    assert docx_lines(buf.getvalue()) == ["a b c & d"]


def test_vtt_email_voice_tag_keeps_only_the_local_part():
    v = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\n<v alex@example.com>hello there</v>\n"
    assert parse_file("a.vtt", v.encode())[0]["name"] == "alex"
