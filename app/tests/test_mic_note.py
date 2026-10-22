"""Decision 30: "No speech detected on your mic" for 2-channel jobs (Job.mic_note, Job.hidden_count)."""
import sqlite3

from whisper_app.db import Database
from whisper_app.mcp_tools import LocalBackend, with_mic_note


def seg(start, end, text, speaker="you", filtered=False, reason=None):
    return {"idx": 0, "start": start, "end": end, "text": text, "speaker": speaker, "filtered": filtered,
            "filter_reason": reason}


def seed(h, segments, channels=2, done=True):
    jid = h.svc.store.create(filename="QA-call.webm", source="record", size_bytes=1, audio_sec=600, language_req="en",
                             prompt="", audio_path="/nonexistent", audio_mime="audio/webm", channels=channels)
    plan = {"you": [0, 16000 * 600], "others": [0, 16000 * 600]} if channels == 2 else [0, 16000 * 600]
    h.svc.store.reset_chunks(jid, plan, chunks_total=2 if channels == 2 else 1)
    rows = [dict(s, idx=i, speaker=s["speaker"] if channels == 2 else None) for i, s in enumerate(segments)]
    if channels == 2:
        h.svc.store.merge_chunk(jid, rows, 2, 10.0, "en", 0.99)
    else:
        h.svc.store.append_chunk(jid, rows, 1, 10.0, "en", 0.99)
    if done:
        h.svc.store.finish(jid)
        h.svc.store.update(jid, audio_available=0)
    return jid


OTHERS = [seg(10, 14, "We will ship the release on Friday.", "others"), seg(20, 25, "Any questions?", "others"),
          seg(30, 31, "Thank you.", "others", True, "filler")]


async def test_no_kept_you_segments_is_no_speech(h):
    jid = seed(h, OTHERS + [seg(0, 30, "Thank you.", "you", True, "filler"),
                            seg(40, 70, "Oh my God.", "you", True, "call_long_span")])
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] == "no_speech"
    assert j["hidden_count"] == {"you": 2, "others": 1}
    listed = next(x for x in (await h.client.get("/api/jobs")).json()["items"] if x["id"] == jid)
    assert listed["mic_note"] == "no_speech" and listed["hidden_count"] == {"you": 2, "others": 1}


async def test_silent_mic_with_nothing_filtered_is_no_speech(h):
    jid = seed(h, OTHERS)                                     # every You chunk was skipped by the RMS gate
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] == "no_speech" and j["hidden_count"]["you"] == 0


async def test_under_2s_kept_with_filtered_raw_is_no_speech_but_short_real_answers_alone_are_not(h):
    jid = seed(h, OTHERS + [seg(50, 51.5, "Yes.", "you"), seg(60, 90, "Thank you.", "you", True, "filler")])
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] == "no_speech"
    jid = seed(h, OTHERS + [seg(50, 51.5, "Yes.", "you")])   # 1.5 s, nothing filtered: real (short) speech
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] is None


async def test_real_speech_on_mic_has_no_note(h):
    jid = seed(h, OTHERS + [seg(50, 56, "I can take that ticket this week.", "you"),
                            seg(60, 90, "Thank you.", "you", True, "filler")])
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] is None and j["hidden_count"] == {"you": 1, "others": 1}


async def test_mono_jobs_have_neither_field(h):
    jid = seed(h, [seg(0, 2, "مرحبا", None)], channels=1)
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] is None and j["hidden_count"] is None


async def test_not_shown_until_done(h):
    jid = seed(h, OTHERS, done=False)
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["status"] != "done" and j["mic_note"] is None


async def test_refilter_recomputes(h):
    """The call rule hides a long 3-word You line; switching the rule off and refiltering brings it back."""
    jid = seed(h, OTHERS + [seg(100, 130, "Oh my God.", "you")])
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] is None      # stored before the filters
    await h.client.post(f"/api/jobs/{jid}/refilter")
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] == "no_speech" and j["hidden_count"]["you"] == 1
    await h.client.put("/api/settings", json={"filler_call_rule": False})
    await h.client.post(f"/api/jobs/{jid}/refilter")
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] is None and j["hidden_count"]["you"] == 0


async def test_mcp_transcript_note(h):
    jid = seed(h, OTHERS + [seg(0, 30, "Thank you.", "you", True, "filler")])
    r = h.svc.store.row(jid)
    backend = LocalBackend(h.svc)
    text = await backend._get_transcript(job_id=jid, format="text", ctx=None)
    assert text.startswith("[You] No speech detected on your mic (1 hidden line)\n\n")
    assert "Friday" in text
    vtt = await backend._get_transcript(job_id=jid, format="vtt", ctx=None)
    assert vtt.startswith("WEBVTT\n\nNOTE [You] No speech detected on your mic (1 hidden line)\n\n")
    srt = await backend._get_transcript(job_id=jid, format="srt", ctx=None)
    assert "No speech" not in srt and srt.startswith("1\n")
    js = await backend._get_transcript(job_id=jid, format="json", ctx=None)
    assert '"mic_note": "no_speech"' in js
    assert with_mic_note("x", "timestamps", r).startswith("[You] No speech")
    listed = await backend._list_jobs(limit=5, query="", ctx=None)
    assert next(j for j in listed["jobs"] if j["id"] == jid)["mic_note"] == "no_speech"


def test_migration_backfills_existing_jobs(tmp_path):
    """A DB from before decision 30 (no mic_note columns) gets them filled for 2-channel jobs on open."""
    path = str(tmp_path / "old.db")
    db = Database(path)
    db.close()
    con = sqlite3.connect(path)
    for col in ("mic_note", "hidden_you", "hidden_others"):
        con.execute(f"ALTER TABLE jobs DROP COLUMN {col}")
    ins = ("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, created_at, channels)"
           " VALUES(?, 'f', 'record', 1, 'en', 'done', '2026-10-22T00:00:00Z', ?)")
    con.execute(ins, ("CALL", 2))
    con.execute(ins, ("MONO", 1))
    con.execute(ins, ("TALK", 2))
    segs = [("CALL", 0, 0, 30, "Thank you.", "you", 1), ("CALL", 1, 10, 14, "Hello", "others", 0),
            ("MONO", 0, 0, 2, "hi", None, 0),
            ("TALK", 0, 0, 6, "I will do it", "you", 0), ("TALK", 1, 7, 9, "ok", "others", 1)]
    con.executemany('INSERT INTO segments(job_id, idx, start, "end", text, speaker, filtered) VALUES(?,?,?,?,?,?,?)',
                    segs)
    con.commit()
    con.close()
    db = Database(path)
    rows = {r["id"]: r for r in db.all("SELECT id, mic_note, hidden_you, hidden_others FROM jobs")}
    assert (rows["CALL"]["mic_note"], rows["CALL"]["hidden_you"], rows["CALL"]["hidden_others"]) == ("no_speech", 1, 0)
    assert rows["MONO"]["mic_note"] is None
    assert (rows["TALK"]["mic_note"], rows["TALK"]["hidden_others"]) == (None, 1)
    assert db.one("SELECT COUNT(*) AS n FROM segments")["n"] == 5          # segments untouched
    db.close()


async def test_mostly_hidden_with_few_kept_words_is_no_speech(h):
    """Rule 2 (the owner's call): >= 80% of You segments hidden and <= 12 kept words, however long their spans."""
    hidden = [seg(100 + i * 10, 105 + i * 10, "Thank you.", "you", True, "silent") for i in range(8)]
    kept = [seg(300, 309, "Okay see you all later then", "you"), seg(320, 322, "Thank you very much.", "you")]
    jid = seed(h, OTHERS + hidden + kept)                    # 8/10 hidden, 10 kept words, 11 s of kept spans
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["mic_note"] == "no_speech" and j["hidden_count"]["you"] == 8


async def test_rule_2_boundaries(h):
    hidden = [seg(100 + i * 10, 105 + i * 10, "Thank you.", "you", True, "silent") for i in range(7)]
    kept = [seg(300, 309, "Okay see you all later then", "you"), seg(320, 322, "Thank you very much.", "you"),
            seg(330, 331, "Okay.", "you")]
    jid = seed(h, OTHERS + hidden + kept)                    # 7/10 hidden (< 80%): real speech, no note
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] is None
    hidden = [seg(100 + i * 10, 105 + i * 10, "Thank you.", "you", True, "silent") for i in range(9)]
    kept = [seg(300, 309, "I think   we can ship the release on Friday if QA passes today", "you")]
    jid = seed(h, OTHERS + hidden + kept)                    # 90% hidden but 13 words (extra spaces don't count)
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] is None


async def test_owner_like_call_with_real_mic_lines_is_not_flagged(h):
    """Like <job-id>: You has 10 real lines and some hidden ones (12 of 22)."""
    hidden = [seg(i * 5, i * 5 + 2, "Thank you.", "you", True, "silent") for i in range(12)]
    kept = [seg(100 + i * 10, 104 + i * 10, f"real answer number {i} about the ticket", "you") for i in range(10)]
    jid = seed(h, OTHERS + hidden + kept)
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["mic_note"] is None
