"""P5 S7: transcript-file import (Teams .vtt / .docx, Meet .txt), offset estimate, the speaker vote, apply / undo.
Invented names only; synthetic files (the real exports are not checked); no network."""
import io
import os
import zipfile

import pytest

from whisper_app.meetings import MeetingError
from whisper_app.transcript_import import estimate_offset, parse_file

L = ["okay everyone let us start with the launch checklist for the week",
     "sure I went through it last night and most of it is green now",
     "great what is still open on the venue for the customer preview",
     "nothing booked yet I will book the venue for the customer preview this week",
     "perfect can you check the pricing page copy with legal before friday",
     "yes I will take that one and send the revised plan"]
# (name, start, end) in the file's own clock; the recording started 38 s into the transcript clock
WHO = [("Alex Example", 0, 8), ("Sam Sample", 9, 16), ("Alex Example", 17, 25), ("Riley Test", 26, 34),
       ("Sam Sample", 35, 43), ("Sam Sample", 44, 52)]
OFFSET = 38


def ts(s):
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}.000"


VTT = "WEBVTT\n\n" + "\n".join(f"{i}/1-0\n{ts(a)} --> {ts(b)}\n<v {n}>{t}</v>\n" for i, ((n, a, b), t) in enumerate(zip(WHO, L)))
TXT = "\n".join(f"{ts(a)[:-4]}\n{n}: {t}" for (n, a, b), t in zip(WHO, L))
TEAMS_DOCX_LINES = [f"{n}   0:{a // 60:02}:{a % 60:02}\n{t}" for (n, a, b), t in zip(WHO, L)]


def docx(lines):
    paras = "".join(f"<w:p><w:r><w:t>{ln}</w:t></w:r></w:p>" for ln in "\n".join(lines).split("\n"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="x"><w:body>{paras}</w:body></w:document>')
    return buf.getvalue()


# ---------------------------------------------------------------- parsers
def test_vtt_voice_tags_and_cue_ids():
    e = parse_file("t.vtt", VTT.encode())
    assert [(x["name"], x["start"], x["end"]) for x in e[:2]] == [("Alex Example", 0.0, 8.0), ("Sam Sample", 9.0, 16.0)]
    two = "WEBVTT\n\n00:00:01.000 --> 00:00:05.500\n<v Alex Example>hello there</v><v Sam Sample>hi</v>\n"
    assert [(x["name"], x["text"]) for x in parse_file("t.vtt", two.encode())] == [("Alex Example", "hello there"), ("Sam Sample", "hi")]


def test_teams_docx_name_and_time_header():
    e = parse_file("t.docx", docx(TEAMS_DOCX_LINES))
    assert len(e) == 6 and e[1]["name"] == "Sam Sample" and e[1]["start"] == 9.0 and e[1]["text"] == L[1]
    assert e[0]["end"] == 9.0                                     # no end in the file: up to the next entry


def test_meet_txt_time_line_then_name_colon_and_inline():
    e = parse_file("m.txt", TXT.encode())
    assert [x["name"] for x in e] == [n for n, _, _ in WHO] and e[3]["start"] == 26.0
    inline = "[0:00:05] Alex Example: hello\ncontinued here\n0:00:09 Sam Sample\nsecond"
    e = parse_file("m.txt", inline.encode())
    assert [(x["name"], x["start"], x["text"]) for x in e] == [("Alex Example", 5.0, "hello continued here"),
                                                                ("Sam Sample", 9.0, "second")]


@pytest.mark.parametrize("name,data,code", [
    ("t.vtt", b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nno voice tag here\n", "no_names"),
    ("t.txt", b"Note: remember this\nnothing with a time", "no_names"),
    ("t.pdf", b"x", "bad_type"), ("noext", b"x", "bad_type"),
    ("t.docx", b"not a zip", "unreadable"), ("t.txt", b"\xff\xfe\x00bad", "unreadable"),
    ("t.docx", docx(["nothing useful"]), "no_names")])
def test_bad_files(name, data, code):
    with pytest.raises(MeetingError) as e:
        parse_file(name, data)
    assert e.value.status == 422 and e.value.code == code


# ---------------------------------------------------------------- offset
def segs(offset=OFFSET):
    return [{"idx": i, "start": a + offset, "end": b + offset, "text": t.replace("okay", "ok"), "speaker": "others"}
            for i, ((_, a, b), t) in enumerate(zip(WHO, L))]


def test_offset_found_within_the_window():
    entries = parse_file("t.vtt", VTT.encode())
    assert estimate_offset(segs(), entries) == (38.0, True)
    assert estimate_offset(segs(-60), entries) == (-60.0, True)


def test_offset_unknown_without_shared_text_or_beyond_window():
    entries = parse_file("t.vtt", VTT.encode())
    other = [dict(s, text="completely different words about something else entirely") for s in segs()]
    assert estimate_offset(other, entries) == (0.0, False)
    assert estimate_offset(segs(500), entries) == (0.0, False)


# ---------------------------------------------------------------- the routes
def seed(h, speakers=True):
    store = h.svc.store
    jid = store.create(filename="Call.wav", source="upload", size_bytes=1, audio_sec=100, language_req="en", prompt="",
                       audio_path=None, audio_mime="audio/wav", channels=1)
    store.reset_chunks(jid, [0, 16000 * 100], chunks_total=1)
    s = segs()
    s.append({"start": 90.0, "end": 100.0, "text": "tail words that nobody wrote down anywhere", "speaker": "others"})
    store.append_chunk(jid, [dict(x, idx=i) for i, x in enumerate(s)], 1, 1.0, "en", 0.99)
    store.finish(jid)
    if speakers:
        keys = {"Alex Example": "spk_1", "Sam Sample": "spk_2", "Riley Test": "spk_3"}
        for n, k in keys.items():
            h.svc.db.execute("INSERT INTO job_speakers(job_id, key, lane, ordinal) VALUES(?,?,?,?)",
                             (jid, k, "mono", int(k[-1])))
        for i, (n, _, _) in enumerate(WHO):
            h.svc.db.execute("UPDATE segments SET speaker_key=? WHERE job_id=? AND idx=?", (keys[n], jid, i))
        h.svc.db.execute("INSERT INTO job_speakers(job_id, key, lane, ordinal) VALUES(?,?,?,?)", (jid, "spk_4", "mono", 4))
        h.svc.db.execute(h.svc.speakers._RECOUNT, (jid,))
    return jid


async def attendee(h, jid, name):
    await h.client.put(f"/api/jobs/{jid}/meeting", json={"title": "Sync"})
    return (await h.client.post(f"/api/jobs/{jid}/meeting/attendees", json={"name": name})).json()


async def upload(h, jid, name="t.vtt", data=VTT.encode(), **kw):
    return await h.client.post(f"/api/jobs/{jid}/meeting/transcript-file", files={"file": (name, data)}, **kw)


async def test_upload_proposes_names_for_speakers(h):
    jid = seed(h)
    await attendee(h, jid, "Alex Example")
    await attendee(h, jid, "Jordan Demo")
    r = await upload(h, jid)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["entries"] == 6 and p["names"] == ["Alex Example", "Riley Test", "Sam Sample"]
    assert p["offset_sec"] == 38.0 and p["aligned"] is True and p["lines"] == []
    rows = {m["speaker_key"]: m for m in p["mapping"]}
    assert (rows["spk_1"]["name"], rows["spk_1"]["confidence"], rows["spk_1"]["share"]) == ("Alex Example", "high", 1.0)
    assert rows["spk_1"]["attendee_id"] and rows["spk_2"]["attendee_id"] is None       # Sam is not an attendee
    assert rows["spk_2"]["label"] == "Speaker 2" and rows["spk_3"]["name"] == "Riley Test"
    assert rows["spk_4"]["name"] is None and rows["spk_4"]["confidence"] is None       # no speech mapped
    assert [s["name"] for s in p["silent"]] == ["Jordan Demo"]
    assert (await h.client.get(f"/api/jobs/{jid}/meeting/names")).json() == p
    assert "transcript" in (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["imported"]
    assert h.svc.speakers.get(jid, "spk_1")["label"] is None and h.svc.people.listing() == []      # nothing written yet


async def test_mixed_speaker_is_unsure_with_candidates(h):
    jid = seed(h)
    h.svc.db.execute("UPDATE segments SET speaker_key='spk_4' WHERE job_id=? AND idx IN (1, 3)", (jid,))   # Sam + Riley
    p = (await upload(h, jid)).json()
    row = next(m for m in p["mapping"] if m["speaker_key"] == "spk_4")
    assert row["confidence"] == "unsure" and row["name"] is None
    assert {c["name"] for c in row["candidates"]} == {"Sam Sample", "Riley Test"} and row["share"] < 0.6


async def test_you_row_uses_the_self_attendee(h):
    jid = seed(h)
    h.svc.db.execute("INSERT INTO job_speakers(job_id, key, lane, ordinal) VALUES(?,?,?,?)", (jid, "you", "you", 0))
    a = await attendee(h, jid, "Sam Sample")
    await h.client.patch(f"/api/jobs/{jid}/meeting/attendees/{a['id']}", json={"is_self": True})
    rows = {m["speaker_key"]: m for m in (await upload(h, jid)).json()["mapping"]}
    assert (rows["you"]["name"], rows["you"]["attendee_id"], rows["you"]["confidence"]) == ("Sam Sample", a["id"], "high")
    assert rows["you"]["label"] == "You"


async def test_without_speakers_each_line_gets_a_name(h):
    jid = seed(h, speakers=False)
    p = (await upload(h, jid)).json()
    assert p["mapping"] == [] and [l["name"] for l in p["lines"]] == [n for n, _, _ in WHO]
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [{"speaker_key": "spk_1", "name": "X"}]})
    assert r.status_code == 409 and r.json()["code"] == "speakers_missing"


async def test_apply_writes_labels_through_p4_and_undo_restores(h):
    jid = seed(h)
    a = await attendee(h, jid, "Alex Example")
    await upload(h, jid)
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [
        {"speaker_key": "spk_1", "attendee_id": a["id"]}, {"speaker_key": "spk_2", "name": "  Sam   Sample "}]})
    assert r.status_code == 200, r.text
    ap = r.json()["applied"]
    assert ap == [{"speaker_key": "spk_1", "name": "Alex Example", "previous_label": None},
                  {"speaker_key": "spk_2", "name": "Sam Sample", "previous_label": None}]
    assert h.svc.speakers.get(jid, "spk_1")["name"] == "Alex Example"
    segs_ = (await h.client.get(f"/api/jobs/{jid}")).json()["segments"]
    assert segs_[1]["speaker_name"] == "Sam Sample"
    att = (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][0]
    assert att["speaker_key"] == "spk_1" and att["talk_sec"] == 16.0
    assert h.svc.people.listing() == []                                   # no people rows from file names
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [
        {"speaker_key": k["speaker_key"], "name": k["previous_label"]} for k in ap]})
    assert r.status_code == 200 and h.svc.speakers.get(jid, "spk_1")["name"] == "Speaker 1"
    assert (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][0]["speaker_key"] is None


async def test_apply_validates_before_writing(h):
    jid = seed(h)
    await upload(h, jid)
    for row, status, code in (({"speaker_key": "nope", "name": "X"}, 404, "speaker_not_found"),
                              ({"speaker_key": "spk_1", "attendee_id": "nope"}, 404, "attendee_not_found"),
                              ({"speaker_key": "spk_1", "name": "  "}, 422, "invalid")):
        r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply",
                                json={"mapping": [{"speaker_key": "spk_2", "name": "Fine"}, row]})
        assert (r.status_code, r.json()["code"]) == (status, code)
        assert h.svc.speakers.get(jid, "spk_2")["label"] is None           # the good row was not applied either
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [{"speaker_key": "spk_1", "x": 1}]})
    assert r.status_code == 422


async def test_apply_refuses_a_job_that_is_not_done(h):
    jid = seed(h)
    await upload(h, jid)
    h.svc.store.update(jid, status="running")
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": [{"speaker_key": "spk_1", "name": "X"}]})
    assert (r.status_code, r.json()["code"]) == (409, "not_done")
    assert h.svc.speakers.get(jid, "spk_1")["label"] is None


async def test_upload_refusals_and_limits(h):
    jid = seed(h)
    for name, data, code in (("a.vtt", b"WEBVTT\n", "no_names"), ("a.exe", b"x", "bad_type"), ("a.docx", b"zzz", "unreadable")):
        r = await upload(h, jid, name, data)
        assert (r.status_code, r.json()["code"]) == (422, code) and {"error", "detail"} <= set(r.json())
    r = await upload(h, jid, "a.txt", b"x" * ((10 << 20) + (2 << 20)))
    assert r.status_code == 413
    r = await h.client.post(f"/api/jobs/{jid}/meeting/transcript-file", data={"x": "1"})
    assert r.status_code == 400
    assert (await upload(h, "missing")).status_code == 404
    assert not [n for n in os.listdir(h.svc.tmp) if n.startswith(".upload-")]
    r = await h.client.get(f"/api/jobs/{seed(h)}/meeting/names")
    assert r.status_code == 404                                           # no meeting / no file imported yet


async def test_reupload_replaces_the_entries(h):
    jid = seed(h)
    await upload(h, jid)
    p = (await upload(h, jid, "m.txt", TXT.encode())).json()
    assert p["entries"] == 6
    n = h.svc.db.one("SELECT COUNT(*) AS n FROM meeting_transcript_entries")["n"]
    assert n == 6


async def test_writes_refuse_a_cross_site_origin(h):
    jid = seed(h)
    evil = {"Origin": "https://evil.example.com"}
    assert (await upload(h, jid, headers=evil)).status_code == 403
    r = await h.client.post(f"/api/jobs/{jid}/meeting/names/apply", json={"mapping": []}, headers=evil)
    assert r.status_code == 403

