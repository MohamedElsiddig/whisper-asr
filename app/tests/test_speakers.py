"""P4 S1: speakers backend — pipeline with a fake engine, alignment, labels, rename / merge / reassign, re-run,
exports / documents / MCP names, search + meaning index, retention hold, suggestions (A87). No model, no network."""
import asyncio
import os
import shutil
import subprocess

import pytest
from speaker_fakes import FakeEngine

from whisper_app import embeddings
from whisper_app.speakers import SpeakerError, align, carry_over, parse_hint, parse_upload_fields

SEGS = [{"start": 0.0, "end": 4.0, "text": "welcome everyone to the budget meeting"},
        {"start": 5.0, "end": 9.0, "text": "thanks, the numbers look fine to me"},
        {"start": 10.0, "end": 14.0, "text": "I agree with the numbers"},
        {"start": 15.0, "end": 19.0, "text": "then we are done"}]
TURNS = {"mono": [(0.0, 4.5, "A"), (4.8, 9.2, "B"), (9.8, 14.2, "B"), (14.8, 19.5, "A")]}


@pytest.fixture(scope="session")
def stereo(tmp_path_factory):
    p = tmp_path_factory.mktemp("stereo") / "call.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-f", "lavfi",
                    "-i", "sine=frequency=660:duration=3", "-filter_complex", "[0][1]amerge=inputs=2", "-ar", "16000",
                    str(p)], check=True)
    return p


def seed(h, wav, segs=None, *, channels=1, source="upload", audio_sec=100, speakers=None):
    """A finished job with stored segments and real audio on disk (the engine is fake, the decode is real)."""
    segs = [dict(s) for s in (segs if segs is not None else SEGS)]
    jid = h.svc.store.create(filename="Team call.wav", source=source, size_bytes=1, audio_sec=audio_sec,
                             language_req="en", prompt="", audio_path=None, audio_mime="audio/wav", channels=channels)
    dest = f"{h.svc.uploads}/{jid}.wav"
    shutil.copy(wav, dest)
    h.svc.store.update(jid, audio_path=dest, audio_available=1)
    h.svc.store.reset_chunks(jid, [0, 16000 * 100], chunks_total=1)
    h.svc.store.append_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segs)], 1, 1.0, "en", 0.99)
    h.svc.store.finish(jid)
    h.svc.speakers.init_job(jid, speakers)
    h.svc.search.index_job(jid)
    return jid


async def run(h, jid, body=None):
    r = await h.client.post(f"/api/jobs/{jid}/speakers/run", json=body or {})
    assert r.status_code == 202, r.text
    return await wait(h, jid)


async def wait(h, jid, want=("done", "failed", "skipped"), timeout=10.0):
    end = asyncio.get_running_loop().time() + timeout
    while True:
        j = h.svc.store.public(jid)
        if j["speakers"]["status"] in want:
            return j
        assert asyncio.get_running_loop().time() < end, f"timeout, speakers {j['speakers']}"
        await asyncio.sleep(0.02)


async def speakers(h, jid):
    return (await h.client.get(f"/api/jobs/{jid}/speakers")).json()


async def segs(h, jid):
    return (await h.client.get(f"/api/jobs/{jid}")).json()["segments"]


@pytest.fixture
async def sp(h, monkeypatch):
    h.svc.speakers.engine = FakeEngine(TURNS)
    for mod in ("speakers", "people"):                       # the test turns are 4-8 s long; the real floor is 10 s
        monkeypatch.setattr(f"whisper_app.{mod}.MIN_ENROL_SEC", 5.0)
    return h


# ---------------------------------------------------------------- pure
def test_align_largest_overlap_nearest_and_lanes():
    turns = {"mono": [(0.0, 4.0, "a"), (4.0, 10.0, "b")]}

    def seg(i, a, b, who=None):
        return {"idx": i, "start": a, "end": b, "speaker": who}

    out = align([seg(0, 3.0, 6.0), seg(1, 3.5, 4.5), seg(2, 10.5, 11.0), seg(3, 13.0, 14.0)], turns, {})
    assert out == {0: "b", 1: "a", 2: "b", 3: None}          # straddle -> larger share; <=1 s away -> nearest; else none
    call = {"others": [(0.0, 5.0, "x")]}
    out = align([seg(0, 1, 2, "others"), seg(1, 1, 2, "you")], call, {"you": "you"})
    assert out == {0: "x", 1: "you"}


def test_carry_over_maps_by_shared_time_one_to_one():
    old = [("mono", 0, 10, "s1"), ("mono", 10, 20, "s2")]
    new = [("mono", 0, 9, "p2"), ("mono", 11, 20, "p1"), ("mono", 30, 31, "p3")]
    assert carry_over(old, new) == {"p2": "s1", "p1": "s2"}


def test_hint_and_form_validation():
    assert parse_hint({"num": 3, "mic_multi": True}) == {"num": 3, "mic_multi": True}
    for bad in ({"num": 0}, {"num": "2"}, {"min": 5, "max": 2}, {"num": 2, "min": 1}, {"x": 1}, {"mic_multi": "yes"}):
        with pytest.raises(SpeakerError) as e:
            parse_hint(bad)
        assert e.value.status == 422
    assert parse_upload_fields({}) is None
    assert parse_upload_fields({"speakers": "off"}) == {"mode": "off", "hint": {}}
    assert parse_upload_fields({"num_speakers": "2"}) == {"mode": "auto", "hint": {"num": 2}}
    with pytest.raises(SpeakerError):
        parse_upload_fields({"speakers": "maybe"})


# ---------------------------------------------------------------- the step
async def test_default_job_reports_no_speakers(h, wav):
    jid = seed(h, wav)
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["speakers"] == {"status": "none", "error": None, "model": None, "at": None, "count": None, "hint": None}
    assert j["speakers_list"] == [] and "speaker_key" not in j["segments"][0]


async def test_run_labels_by_first_appearance_and_aligns(sp, wav):
    jid = seed(sp, wav)
    j = await run(sp, jid)
    assert j["speakers"]["status"] == "done" and j["speakers"]["count"] == 2 and j["speakers"]["model"] == "fake-diarizer"
    lines = await segs(sp, jid)
    assert [s["speaker_key"] for s in lines] == ["s1", "s2", "s2", "s1"]
    assert [s["speaker_name"] for s in lines] == ["Speaker 1", "Speaker 2", "Speaker 2", "Speaker 1"]
    assert all(s["speaker"] is None and s["speaker_manual"] is False for s in lines)
    lst = await speakers(sp, jid)
    assert [(x["key"], x["name"], x["ordinal"], x["segments"]) for x in lst] == [
        ("s1", "Speaker 1", 1, 2), ("s2", "Speaker 2", 2, 2)]
    assert lst[0]["talk_sec"] == 8.0 and lst[0]["person"] is None and lst[0]["match"] is None
    assert sp.svc.speakers.engine.calls[0]["samples"] > 0


async def test_failure_never_fails_the_job_and_no_engine_is_refused(sp, wav):
    jid = seed(sp, wav)
    sp.svc.speakers.engine.fail = RuntimeError("boom with secret text")
    j = await run(sp, jid)
    assert j["status"] == "done" and j["speakers"]["status"] == "failed" and j["speakers"]["error"] == "RuntimeError"
    assert "secret" not in str(j)
    sp.svc.speakers.engine.fail = None
    assert (await run(sp, jid))["speakers"]["status"] == "done"          # Try again
    sp.svc.speakers.engine = None
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/run", json={})
    assert r.status_code == 409 and r.json()["code"] == "no_engine"


async def test_run_errors(sp, wav):
    assert (await sp.client.post("/api/jobs/nope/speakers/run", json={})).status_code == 404
    running = sp.svc.store.create(filename="x.wav", source="upload", size_bytes=1, audio_sec=100, language_req="en",
                                  prompt="", audio_path="/nonexistent", audio_mime="audio/wav")
    r = await sp.client.post(f"/api/jobs/{running}/speakers/run", json={})
    assert r.status_code == 409 and r.json()["code"] == "not_done"
    gone = seed(sp, wav)
    sp.svc.store.update(gone, audio_available=0)
    r = await sp.client.post(f"/api/jobs/{gone}/speakers/run", json={})
    assert r.status_code == 409 and r.json()["code"] == "audio_gone"
    ok = seed(sp, wav)
    for bad in ({"num": 0}, {"min": 4, "max": 2}, {"num": 2, "max": 3}, {"nope": 1}):
        assert (await sp.client.post(f"/api/jobs/{ok}/speakers/run", json=bad)).status_code == 422
    sp.svc.store.update(ok, speakers_status="running")
    r = await sp.client.post(f"/api/jobs/{ok}/speakers/run", json={})
    assert r.status_code == 409 and r.json()["code"] == "running"
    sp.svc.store.update(ok, speakers_status=None)
    j = await run(sp, ok, {"num": 2})
    assert j["speakers"]["hint"] == {"num": 2} and sp.svc.speakers.engine.calls[-1]["num"] == 2


async def test_auto_rules(sp, wav):
    def ok(jid):
        return sp.svc.speakers.eligible(sp.svc.store.row(jid))

    assert ok(seed(sp, wav, audio_sec=120))
    assert not ok(seed(sp, wav, audio_sec=30))                                                # under 1 minute
    for src in ("api", "mcp", "dictation", "homeassistant"):
        assert not ok(seed(sp, wav, source=src))
    assert ok(seed(sp, wav, source="link")) and ok(seed(sp, wav, source="record"))
    assert not ok(seed(sp, wav, speakers={"mode": "off", "hint": {}}))                          # the upload said off
    assert ok(seed(sp, wav, source="api", audio_sec=10, speakers={"mode": "auto", "hint": {"num": 2}}))   # asked for
    await sp.client.put("/api/settings", json={"speakers_auto": False})
    assert not ok(seed(sp, wav))
    s = (await sp.client.get("/api/settings")).json()
    assert s["speakers_auto"] is False and s["speakers_min_sec"] == 60 and s["voice_match_threshold"] > 0
    sp.svc.speakers.engine = None
    await sp.client.put("/api/settings", json={"speakers_auto": True})
    assert not ok(seed(sp, wav))                                                              # no engine installed


async def test_upload_runs_the_step_by_itself(sp, wav):
    await sp.client.put("/api/settings", json={"speakers_min_sec": 0})
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 1.5, "A"), (1.5, 3.0, "B")]})
    job = await sp.upload(wav)
    await sp.wait_status(job["id"])
    j = await wait(sp, job["id"])
    assert j["speakers"]["status"] == "done" and j["speakers"]["count"] == 2
    off = await sp.upload(wav, speakers="off")
    await sp.wait_status(off["id"])
    assert (await sp.client.get(f"/api/jobs/{off['id']}")).json()["speakers"]["status"] == "skipped"
    with open(wav, "rb") as f:
        bad = await sp.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"speakers": "maybe"})
    assert bad.status_code == 422
    hinted = await sp.upload(wav, speakers="auto", num_speakers="2")
    await sp.wait_status(hinted["id"])
    assert (await wait(sp, hinted["id"]))["speakers"]["hint"] == {"num": 2}


async def test_audio_retention_zero_waits_for_the_step_then_deletes(sp, wav):
    await sp.client.put("/api/settings", json={"speakers_min_sec": 0, "audio_retention_days": 0})
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 1.5, "A"), (1.5, 3.0, "B")]})
    job = await sp.upload(wav)
    await sp.wait_status(job["id"])
    j = await wait(sp, job["id"])
    assert j["speakers"]["status"] == "done"                        # it could decode: the audio was still there
    for _ in range(100):
        if not sp.svc.store.row(job["id"])["audio_available"]:
            break
        await asyncio.sleep(0.02)
    assert not sp.svc.store.row(job["id"])["audio_available"]       # ...and it is gone right after


# ---------------------------------------------------------------- names
async def test_rename_person_and_clear(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    r = await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "  Sara   Ali "})
    assert r.status_code == 200 and r.json()["name"] == "Sara Ali" and r.json()["label"] == "Sara Ali"
    lines = await segs(sp, jid)
    assert [s["speaker_name"] for s in lines] == ["Sara Ali", "Speaker 2", "Speaker 2", "Sara Ali"]
    # a typed new name makes a person without a voice and links it (design 78-2)
    r = await sp.client.patch(f"/api/jobs/{jid}/speakers/s2", json={"person_name": "Omar"})
    assert r.json()["person"]["name"] == "Omar" and r.json()["match"] == "manual" and r.json()["label"] is None
    people = (await sp.client.get("/api/people")).json()
    assert [(p["name"], p["recordings"], p["voiceprints"]) for p in people] == [("Omar", 1, [])]
    # renaming the person renames every line in every recording
    pid = people[0]["id"]
    assert (await sp.client.patch(f"/api/people/{pid}", json={"name": "Omar K"})).status_code == 200
    assert (await segs(sp, jid))[1]["speaker_name"] == "Omar K"
    # clearing the label falls back to the person, then to "Speaker N"
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": None})
    assert (await segs(sp, jid))[0]["speaker_name"] == "Speaker 1"
    await sp.client.delete(f"/api/people/{pid}")
    assert (await segs(sp, jid))[1]["speaker_name"] == "Speaker 2"
    # validation
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={})).status_code == 422
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "x" * 200})).status_code == 422
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"person_id": "nope"})).status_code == 404
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/zz", json={"label": "x"})).status_code == 404
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"bogus": 1})).status_code == 422


async def test_names_in_exports_documents_search_and_meaning(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "Sara"})
    txt = (await sp.client.get(f"/api/jobs/{jid}/export.txt")).text
    assert txt.splitlines()[0] == "Sara: welcome everyone to the budget meeting"
    assert txt.count("Speaker 2: ") == 1                                  # a name only where the speaker changes
    ts = (await sp.client.get(f"/api/jobs/{jid}/export.txt?timestamps=1")).text
    assert "[00:05] Speaker 2: thanks" in ts and "[00:10] Speaker 2: I agree" in ts
    assert "Sara: welcome" in (await sp.client.get(f"/api/jobs/{jid}/export.srt")).text
    js = (await sp.client.get(f"/api/jobs/{jid}/export.json")).json()
    assert js["segments"][0]["speaker_key"] == "s1" and js["segments"][0]["speaker_name"] == "Sara"
    assert [x["name"] for x in js["speakers_list"]] == ["Sara", "Speaker 2"]
    from whisper_app.exports import to_doc_transcript
    assert to_doc_transcript(sp.svc.store.segments(jid)).splitlines()[1] == "[00:05] Speaker 2: thanks, the numbers look fine to me"
    # search: the stored speaker column carries the name, and a rename re-indexes at once
    assert (await sp.client.post("/api/search", json={"q": "budget"})).json()["hits"][0]["speaker"] == "Sara"
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "Sara K"})
    assert (await sp.client.post("/api/search", json={"q": "budget"})).json()["hits"][0]["speaker"] == "Sara K"
    # meaning-search paragraphs split at a speaker change even without a pause
    paras = embeddings.paragraphs([{"idx": 0, "start": 0, "end": 1, "text": "a b", "speaker_key": "s1"},
                                   {"idx": 1, "start": 1.1, "end": 2, "text": "c d", "speaker_key": "s2"}])
    assert len(paras) == 2


async def test_mcp_transcript_carries_names(sp, wav):
    from whisper_app.mcp_tools import LocalBackend
    jid = seed(sp, wav)
    await run(sp, jid)
    out = await LocalBackend(sp.svc)._get_transcript(job_id=jid, format="timestamps", ctx=None)
    assert "[00:00] Speaker 1: welcome" in out


# ---------------------------------------------------------------- merge / reassign / re-run
async def test_merge_renumbers_and_cannot_remove_you(sp, wav):
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 4.5, "A"), (4.8, 9.2, "B"), (9.8, 14.2, "C"), (14.8, 19.5, "A")]})
    jid = seed(sp, wav)
    await run(sp, jid)
    assert [x["key"] for x in await speakers(sp, jid)] == ["s1", "s2", "s3"]
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/merge", json={"from": ["s3"], "into": "s2"})
    assert r.status_code == 200 and [x["key"] for x in r.json()] == ["s1", "s2"]
    assert r.json()[1]["segments"] == 2 and r.json()[1]["talk_sec"] == 8.0
    assert [s["speaker_key"] for s in await segs(sp, jid)] == ["s1", "s2", "s2", "s1"]
    assert (await sp.client.get(f"/api/jobs/{jid}")).json()["speakers"]["count"] == 2
    for body in ({"from": ["s2"], "into": "s2"}, {"from": [], "into": "s1"}, {"from": ["you"], "into": "s1"}):
        assert (await sp.client.post(f"/api/jobs/{jid}/speakers/merge", json=body)).status_code in (404, 422)
    assert (await sp.client.post(f"/api/jobs/{jid}/speakers/merge", json={"from": ["zz"], "into": "s1"})).status_code == 404


async def test_reassign_one_line_and_new_speaker(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    r = await sp.client.patch(f"/api/jobs/{jid}/segments/0/speaker", json={"key": "s2"})
    assert r.status_code == 200 and r.json()["speaker_key"] == "s2" and r.json()["speaker_manual"] is True
    r = await sp.client.patch(f"/api/jobs/{jid}/segments/1/speaker", json={"key": "new"})
    assert r.json()["speaker_key"] == "s3"
    lst = await speakers(sp, jid)
    assert [(x["key"], x["segments"], x["ordinal"]) for x in lst] == [("s1", 1, 1), ("s2", 2, 2), ("s3", 1, 3)]
    r = await sp.client.patch(f"/api/jobs/{jid}/segments/2/speaker", json={"key": None})
    assert r.json()["speaker_key"] is None
    assert (await sp.client.patch(f"/api/jobs/{jid}/segments/0/speaker", json={"key": "zz"})).status_code == 404
    assert (await sp.client.patch(f"/api/jobs/{jid}/segments/99/speaker", json={"key": "s1"})).status_code == 404


async def test_rerun_keeps_renames_and_manual_lines(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s2", json={"label": "Omar"})
    await sp.client.patch(f"/api/jobs/{jid}/segments/0/speaker", json={"key": "s2"})
    # the second run numbers its clusters the other way round (B appears first)
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 4.5, "B"), (4.8, 9.2, "A"), (9.8, 14.2, "A"), (14.8, 19.5, "B")]})
    await run(sp, jid)
    lst = {x["key"]: x for x in await speakers(sp, jid)}
    assert lst["s2"]["label"] == "Omar" and lst["s1"]["label"] is None       # matched by shared turn time
    lines = await segs(sp, jid)
    assert lines[0]["speaker_key"] == "s2" and lines[0]["speaker_manual"] is True   # the manual line stays
    assert lines[3]["speaker_key"] == "s1" and lines[3]["speaker_manual"] is False


async def test_realign_after_a_transcript_swap(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    sp.svc.db.execute("UPDATE segments SET speaker_key=NULL WHERE job_id=?", (jid,))     # what a swap leaves
    sp.svc.speakers.realign(jid)
    assert [s["speaker_key"] for s in await segs(sp, jid)] == ["s1", "s2", "s2", "s1"]


# ---------------------------------------------------------------- calls
async def test_call_keeps_you_and_splits_others(sp, stereo):
    sp.svc.speakers.engine = FakeEngine({"others": [(0.0, 4.5, "A"), (4.8, 9.2, "B"), (14.8, 19.5, "A")]})
    segs_in = [{"start": 0.0, "end": 4.0, "text": "others one", "speaker": "others"},
               {"start": 4.0, "end": 5.0, "text": "my answer", "speaker": "you"},
               {"start": 5.0, "end": 9.0, "text": "others two", "speaker": "others"}]
    jid = seed(sp, stereo, segs_in, channels=2)
    await run(sp, jid)
    lines = await segs(sp, jid)
    assert [(s["speaker"], s["speaker_key"], s["speaker_name"]) for s in lines] == [
        ("others", "s1", "Speaker 1"), ("you", "you", "You"), ("others", "s2", "Speaker 2")]
    lst = await speakers(sp, jid)
    assert [(x["key"], x["lane"], x["ordinal"]) for x in lst] == [("you", "you", 0), ("s1", "others", 1), ("s2", "others", 2)]
    txt = (await sp.client.get(f"/api/jobs/{jid}/export.txt")).text
    assert txt.splitlines() == ["Speaker 1: others one", "You: my answer", "Speaker 2: others two"]
    await sp.client.patch(f"/api/jobs/{jid}/speakers/you", json={"label": "Me"})
    assert (await segs(sp, jid))[1]["speaker_name"] == "Me"


async def test_call_several_people_on_my_mic_diarizes_the_mic_too(sp, stereo):
    sp.svc.speakers.engine = FakeEngine({"others": [(0.0, 4.5, "A")], "you": [(4.0, 9.0, "B"), (9.5, 10.0, "C")]})
    segs_in = [{"start": 0.0, "end": 4.0, "text": "others", "speaker": "others"},
               {"start": 4.5, "end": 8.5, "text": "mine", "speaker": "you"},
               {"start": 9.5, "end": 10.0, "text": "my colleague", "speaker": "you"}]
    jid = seed(sp, stereo, segs_in, channels=2)
    j = await run(sp, jid, {"mic_multi": True})
    assert j["speakers"]["hint"] == {"mic_multi": True} and len(sp.svc.speakers.engine.calls) == 2
    lines = await segs(sp, jid)
    assert [s["speaker_key"] for s in lines] == ["s1", "you", "s2"]      # the largest mic cluster is `you`
    assert [(x["key"], x["lane"]) for x in await speakers(sp, jid)] == [("you", "you"), ("s1", "others"), ("s2", "you")]


# ---------------------------------------------------------------- A87 suggestions
async def test_suggested_name_use_and_dismiss(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    sp.svc.speakers.set_suggestion(jid, "s1", "  Jon ", "I'm Jon, nice to meet you")
    sp.svc.speakers.set_suggestion(jid, "s2", "Sam", "Sam here")
    lst = {x["key"]: x for x in await speakers(sp, jid)}
    assert lst["s1"]["suggestion"] == {"name": "Jon", "quote": "I'm Jon, nice to meet you"} and lst["s1"]["label"] is None
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/s1/suggestion/accept")
    assert r.status_code == 200 and r.json()["name"] == "Jon" and r.json()["suggestion"] is None
    assert (await segs(sp, jid))[0]["speaker_name"] == "Jon"
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/s2/suggestion/dismiss")
    assert r.status_code == 200 and r.json()["suggestion"] is None and r.json()["label"] is None
    sp.svc.speakers.set_suggestion(jid, "s2", "Sam", "again")             # a dismissed one is not suggested again
    assert (await speakers(sp, jid))[1]["suggestion"] is None
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/s2/suggestion/accept")
    assert r.status_code == 404 and r.json()["code"] == "no_suggestion"
    assert (await sp.client.post(f"/api/jobs/{jid}/speakers/s2/suggestion/nope")).status_code == 422


async def test_rerun_keeps_a_pending_suggestion(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    sp.svc.speakers.set_suggestion(jid, "s1", "Jon", "I'm Jon")
    await run(sp, jid)
    assert (await speakers(sp, jid))[0]["suggestion"]["name"] == "Jon"


# ---------------------------------------------------------------- people, consent, voiceprints
async def person(h, name="Sara", **kw):
    r = await h.client.post("/api/people", json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def test_people_crud_and_me(h):
    a = await person(h, "Sara")
    assert a["recognise"] is False and a["consent_at"] is None and a["voiceprints"] == []
    assert (await h.client.post("/api/people", json={"name": "sara"})).status_code == 409
    me = await person(h, "Mo", is_me=True)
    assert me["is_me"] and me["consent_at"]
    other = await person(h, "Nora", is_me=True)                               # at most one "me"
    assert [p["name"] for p in (await h.client.get("/api/people")).json() if p["is_me"]] == ["Nora"]
    r = await h.client.patch(f"/api/people/{a['id']}", json={"name": "Nora"})
    assert r.status_code == 409 and r.json()["code"] == "name_exists"
    assert (await h.client.patch(f"/api/people/{a['id']}", json={"name": " "})).status_code == 422
    assert (await h.client.patch("/api/people/zz", json={"name": "x"})).status_code == 404
    assert (await h.client.delete(f"/api/people/{other['id']}")).status_code == 204
    assert (await h.client.delete(f"/api/people/{other['id']}")).status_code == 404


async def test_consent_gates_recognition_and_enrolment(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara")
    r = await sp.client.patch(f"/api/people/{p['id']}", json={"recognise": True})
    assert r.status_code == 409 and r.json()["code"] == "no_consent"
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    assert r.status_code == 409 and r.json()["code"] == "no_consent"
    r = await sp.client.patch(f"/api/people/{p['id']}", json={"consent": True, "recognise": True})
    assert r.status_code == 200 and r.json()["consent_at"] and r.json()["recognise"] is True
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    assert r.status_code == 201 and r.json()["voiceprints"][0]["source"] == "job" and r.json()["voiceprints"][0]["seconds"] == 8.0
    r = await sp.client.patch(f"/api/people/{p['id']}", json={"consent": False})       # withdrawing switches it off
    assert r.json()["recognise"] is False and r.json()["consent_at"] is None
    assert (await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "zz"})).status_code == 404


async def test_listing_marks_the_speaker_whose_voice_was_remembered(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"person_id": p["id"]})).status_code == 200
    assert not any(x["remembered"] for x in await speakers(sp, jid))
    assert (await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})).status_code == 201
    assert [(x["key"], x["remembered"]) for x in await speakers(sp, jid)] == [("s1", True), ("s2", False)]


async def test_enrol_refuses_too_short_and_forgotten(sp, wav):
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 4.5, "A"), (4.8, 5.2, "B")]})
    jid = seed(sp, wav, SEGS[:2])
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s2"})
    assert r.status_code == 409 and r.json()["code"] == "too_short"
    sp.svc.db.execute("UPDATE job_speakers SET centroid=NULL WHERE job_id=?", (jid,))
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    assert r.status_code == 409 and r.json()["code"] == "no_voice"


async def test_second_recording_recognises_an_enrolled_person(sp, wav):
    first = seed(sp, wav)
    await run(sp, first)
    p = await person(sp, "Sara", is_me=True)
    await sp.client.patch(f"/api/people/{p['id']}", json={"recognise": True})
    assert (await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": first, "key": "s2"})).status_code == 201
    # the next recording: the same two voices, but B speaks first
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 4.5, "B"), (4.8, 9.2, "A"), (9.8, 14.2, "A"), (14.8, 19.5, "B")]})
    second = seed(sp, wav)
    await run(sp, second)
    lst = await speakers(sp, second)
    assert [(x["key"], x["name"], x["match"]) for x in lst] == [("s1", "Sara", "auto"), ("s2", "Speaker 2", None)]
    assert lst[0]["match_score"] == pytest.approx(1.0, abs=1e-3)
    assert (await segs(sp, second))[0]["speaker_name"] == "Sara"
    # another embedding model never matches (vector spaces never mix)
    sp.svc.speakers.engine = FakeEngine({"mono": TURNS["mono"]}, model="other-model")
    third = seed(sp, wav)
    await run(sp, third)
    assert all(x["match"] is None for x in await speakers(sp, third))


async def test_forget_all_voices_keeps_names_and_clear_history_keeps_voices(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"person_id": p["id"]})
    assert (await sp.client.post("/api/voices/forget", json={})).status_code == 400
    assert (await sp.client.post("/api/voices/forget", json={"confirm": "true"})).status_code == 422
    # Clear all history removes recordings (and their fingerprints) but not the people or their voiceprints
    await sp.client.post("/api/history/clear", json={"confirm": True})
    await sp.svc.history.wait()
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM job_speakers")["n"] == 0
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM speaker_turns")["n"] == 0
    assert (await sp.client.get("/api/people")).json()[0]["voiceprints"][0]["source"] == "job"
    # Forget all voices
    jid2 = seed(sp, wav)
    await run(sp, jid2)
    await sp.client.patch(f"/api/jobs/{jid2}/speakers/s1", json={"person_id": p["id"]})
    assert (await speakers(sp, jid2))[0]["enrol_block"] is None
    r = await sp.client.post("/api/voices/forget", json={"confirm": True})
    assert r.json() == {"voiceprints": 1, "centroids": 2}
    assert (await sp.client.get("/api/people")).json()[0]["voiceprints"] == []
    lst = await speakers(sp, jid2)
    assert lst[0]["name"] == "Sara" and lst[0]["can_enrol"] is False           # the name stays, the voice is gone
    assert lst[0]["enrol_block"] == "no_fingerprint"                            # Find speakers again, not "too little speech"
    sp.svc.db.execute("UPDATE jobs SET audio_available=0 WHERE id=?", (jid2,))
    assert (await speakers(sp, jid2))[0]["enrol_block"] == "audio_gone"
    sp.svc.db.execute("UPDATE job_speakers SET talk_sec=1 WHERE job_id=? AND key='s1'", (jid2,))
    assert (await speakers(sp, jid2))[0]["enrol_block"] == "short"
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM job_speakers WHERE centroid IS NOT NULL")["n"] == 0


async def test_delete_one_voiceprint_and_person_cascade(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    vp = (await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})).json()["voiceprints"][0]
    assert (await sp.client.delete(f"/api/people/{p['id']}/voiceprints/{vp['id']}")).status_code == 204
    assert (await sp.client.delete(f"/api/people/{p['id']}/voiceprints/{vp['id']}")).status_code == 404
    await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    await sp.client.delete(f"/api/people/{p['id']}")
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM voiceprints")["n"] == 0


async def test_no_voice_vector_leaves_the_app(sp, wav):
    """Privacy: grep every payload for a known vector's bytes, base64 and hex."""
    import base64
    import json

    import numpy as np
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    raw = sp.svc.db.one("SELECT centroid FROM job_speakers WHERE job_id=? AND key='s1'", (jid,))["centroid"]
    assert len(raw) == 16 and np.frombuffer(raw, dtype="<f4").tolist() == [1.0, 0.0, 0.0, 0.0]
    bodies = [(await sp.client.get(u)).text for u in (
        f"/api/jobs/{jid}", f"/api/jobs/{jid}?include_filtered=1", f"/api/jobs/{jid}/speakers", "/api/people",
        f"/api/jobs/{jid}/export.json", f"/api/jobs/{jid}/export.txt", "/api/jobs", "/api/settings")]
    bodies.append(json.dumps(sp.svc.store.segments(jid)))
    blob = "\n".join(bodies)
    assert base64.b64encode(raw).decode() not in blob and raw.hex() not in blob
    for word in ("centroid", "vec", "[1.0, 0.0"):
        assert word not in blob


async def test_writes_refuse_a_cross_site_origin(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    bad = {"origin": "https://evil.example"}
    assert (await sp.client.post("/api/voices/forget", json={"confirm": True}, headers=bad)).status_code == 403
    assert (await sp.client.post("/api/people", json={"name": "x"}, headers=bad)).status_code == 403
    assert (await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "x"}, headers=bad)).status_code == 403
    assert (await sp.client.get("/api/people", headers=bad)).status_code == 200


async def test_deleting_a_job_removes_its_speakers(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    assert (await sp.client.delete(f"/api/jobs/{jid}")).status_code == 204
    for t in ("job_speakers", "speaker_turns"):
        assert sp.svc.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] == 0


# ---------------------------------------------------------------- review fixes (code-reviewer, S1)
async def test_withdrawing_consent_deletes_the_voiceprints(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    p = await person(sp, "Sara", is_me=True)
    assert (await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})).status_code == 201
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    assert r.status_code == 409 and r.json()["code"] == "already_enrolled"
    r = await sp.client.patch(f"/api/people/{p['id']}", json={"consent": False})
    assert r.json()["voiceprints"] == [] and r.json()["consent_at"] is None
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM voiceprints")["n"] == 0


async def test_secure_delete_is_on(h):
    assert h.svc.db.one("PRAGMA secure_delete")[0] == 1


async def test_forget_while_the_engine_works_drops_the_fingerprints(sp, wav):
    jid = seed(sp, wav)
    sp.svc.speakers.engine.on_call = sp.svc.people.forget            # Forget all voices lands mid-step
    j = await run(sp, jid)
    assert j["speakers"]["status"] == "done"
    assert sp.svc.db.one("SELECT COUNT(*) AS n FROM job_speakers WHERE centroid IS NOT NULL")["n"] == 0
    assert len(await speakers(sp, jid)) == 2                           # the speakers themselves are kept


async def test_shutdown_keeps_the_audio_for_a_retry(sp, wav):
    import threading
    await sp.client.put("/api/settings", json={"audio_retention_days": 0})
    jid = seed(sp, wav)
    gate, started = threading.Event(), threading.Event()
    sp.svc.speakers.engine.on_call = lambda: (started.set(), gate.wait(5))
    r = await sp.client.post(f"/api/jobs/{jid}/speakers/run", json={})
    assert r.status_code == 202
    while not started.is_set():
        await asyncio.sleep(0.02)
    sp.svc.speakers._task.cancel()                                     # what stop() does
    gate.set()
    await sp.svc.speakers.stop()
    row = sp.svc.store.row(jid)
    assert row["audio_available"] == 1 and sp.svc.speakers._audio_ok(row)      # not deleted, not skipped
    assert row["speakers_status"] in ("queued", "running")                    # start() requeues both


async def test_variants_hook_failure_does_not_skip_speakers(sp, wav, monkeypatch):
    def boom(_):
        raise RuntimeError("variants")
    monkeypatch.setattr(sp.svc.variants, "on_complete", boom)
    jid = seed(sp, wav, audio_sec=120)
    sp.svc._job_complete(jid)
    assert (await wait(sp, jid))["speakers"]["status"] == "done"


async def test_upload_auto_without_engine_is_skipped_and_variant_snapshot_has_no_speakers(sp, wav):
    sp.svc.speakers.engine = None
    jid = seed(sp, wav, speakers={"mode": "auto", "hint": {}})
    j = sp.svc.store.public(jid)
    assert j["speakers"]["status"] == "skipped" and j["speakers"]["error"] == "no_engine"
    sp.svc.speakers.engine = FakeEngine(TURNS)
    other = seed(sp, wav)
    await run(sp, other)
    from whisper_app.variants import SPEAKER_KEYS
    assert all(k in sp.svc.store.segments(other)[0] for k in SPEAKER_KEYS)


# ---------------------------------------------------------------- QA fixes: retention vs a pending step, speaker filter
async def test_retention_zero_never_deletes_audio_a_step_still_needs(sp, wav):
    import threading
    jid = seed(sp, wav)
    # a restart found the step running: the startup sweep (and any later one) leaves the audio alone, the step re-runs
    sp.svc.store.update(jid, speakers_status="running")
    await sp.client.put("/api/settings", json={"audio_retention_days": 0})     # a save sweeps at once
    sp.svc.sweep_now()
    assert sp.svc.store.row(jid)["audio_available"] == 1
    sp.svc.speakers.start()
    assert (await wait(sp, jid))["speakers"]["status"] == "done"
    # a settings save while the engine is working
    other = seed(sp, wav)
    gate, started = threading.Event(), threading.Event()
    sp.svc.speakers.engine.on_call = lambda: (started.set(), gate.wait(5))
    assert (await sp.client.post(f"/api/jobs/{other}/speakers/run", json={})).status_code == 202
    while not started.is_set():
        await asyncio.sleep(0.02)
    await sp.client.put("/api/settings", json={"audio_retention_days": 0, "speakers_min_sec": 5})
    assert sp.svc.store.row(other)["audio_available"] == 1
    gate.set()
    await wait(sp, other)
    for _ in range(100):                                     # the step deletes it itself afterwards
        if not sp.svc.store.row(other)["audio_available"]:
            break
        await asyncio.sleep(0.02)
    assert not sp.svc.store.row(other)["audio_available"]


async def test_search_speaker_filter(sp, wav):
    jid = seed(sp, wav)
    await run(sp, jid)
    plain = seed(sp, wav)                                    # a recording with no speakers at all
    r = await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"person_name": "Omar"})
    pid = r.json()["person"]["id"]

    async def hits(q, **kw):
        body = (await sp.client.post("/api/search", json={"q": q, **kw})).json()
        return sorted((h["job_id"], h["idx"]) for h in body["hits"]), body

    assert (await hits("budget", speaker=pid))[0] == [(jid, 0)]
    assert (await hits("numbers", speaker=pid))[0] == []
    assert (await hits("numbers", speaker="unnamed"))[0] == [(jid, 1), (jid, 2)]
    assert (await hits("budget", speaker="unnamed"))[0] == []
    assert (await hits("budget", speaker="you"))[0] == []
    assert (await hits("numbers"))[0] == sorted([(jid, 1), (jid, 2), (plain, 1), (plain, 2)])   # no filter: unchanged
    ids, body = await hits("the", speaker="unnamed")
    assert body["recordings"] == 1 and all(j == jid for j, _ in ids)
    r = await sp.client.post("/api/search", json={"q": "budget", "speaker": pid, "mode": "meaning"})
    assert r.status_code == 422


async def test_refilter_recounts_talk_sec_and_no_engine_marks_auto_jobs(sp, wav):
    jid = seed(sp, wav, audio_sec=120)
    await run(sp, jid)
    lines = await segs(sp, jid)
    s1 = [s for s in lines if s["speaker_key"] == "s1"]
    sp.svc.store.set_filter_flags(jid, [(s1[0]["idx"], True, "filler")])            # a refilter / echo hides a line
    after = {x["key"]: x["talk_sec"] for x in await speakers(sp, jid)}
    assert after["s1"] == round(8.0 - (s1[0]["end"] - s1[0]["start"]), 3)
    # no engine: a job the auto rules want is marked, a short one is left alone
    sp.svc.speakers.engine = None
    long, short = seed(sp, wav, audio_sec=120), seed(sp, wav, audio_sec=30)
    sp.svc.speakers.on_complete(long)
    sp.svc.speakers.on_complete(short)
    j = sp.svc.store.public(long)
    assert j["speakers"]["status"] == "skipped" and j["speakers"]["error"] == "no_engine"
    assert sp.svc.store.public(short)["speakers"]["status"] == "none"


# ---------------------------------------------------------------- S4: voice samples, find in past recordings, clips
def sample(wav, name="me.wav"):
    return {"file": (name, wav.read_bytes(), "audio/wav")}


async def test_voice_sample_enrols_with_consent_and_keeps_nothing(sp, wav):
    p = await person(sp, "Sara")
    url = f"/api/people/{p['id']}/voiceprints/sample"
    sp.svc.speakers.engine.sample_speech = 12.0
    r = await sp.client.post(url, files=sample(wav))
    assert r.status_code == 409 and r.json()["code"] == "no_consent"                  # refused before any audio is kept
    await sp.client.patch(f"/api/people/{p['id']}", json={"consent": True})
    r = await sp.client.post(url, files=sample(wav))
    assert r.status_code == 201, r.text
    vp = r.json()["voiceprints"]
    assert [(v["source"], v["job_id"], v["seconds"]) for v in vp] == [("sample", None, 12.0)]
    assert "vec" not in r.text and "centroid" not in r.text
    assert (await sp.client.get("/api/jobs")).json()["items"] == []                    # never a job
    left = os.listdir(sp.svc.tmp) + os.listdir(sp.svc.uploads)
    assert [f for f in left if f.endswith((".f32", ".part", ".wav"))] == []            # the audio is deleted
    assert (await sp.client.post(url, files=sample(wav), headers={"origin": "https://evil.example"})).status_code == 403
    r = await sp.client.post(url, files={"file": ("x.wav", b"not audio at all", "audio/wav")})
    assert r.status_code == 422 and r.json()["code"] == "bad_audio"
    sp.svc.speakers.engine.sample_speech = 3.0
    r = await sp.client.post(url, files=sample(wav))
    assert r.status_code == 409 and r.json()["code"] == "too_short"
    assert (await sp.client.post(url, data={"x": "1"})).status_code == 400             # not multipart
    sp.svc.speakers.engine = None
    assert (await sp.client.post(url, files=sample(wav))).json()["code"] == "no_engine"
    assert (await sp.client.post("/api/people/zz/voiceprints/sample", files=sample(wav))).status_code == 404


async def test_sample_is_capped_and_forget_during_embedding_wins(sp, tmp_path):
    long = tmp_path / "long.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=150", "-ac", "1",
                    "-ar", "16000", str(long)], check=True)
    p = await person(sp, "Sara", is_me=True)
    url = f"/api/people/{p['id']}/voiceprints/sample"
    r = await sp.client.post(url, files=sample(long))
    assert r.status_code == 201 and r.json()["voiceprints"][0]["seconds"] == 120.0     # decoded only 120 s in
    sp.svc.speakers.engine.on_call = sp.svc.people.forget                              # Forget all voices mid-embed
    r = await sp.client.post(url, files=sample(long))
    assert r.status_code == 409 and r.json()["code"] == "forgotten"
    assert (await sp.client.get("/api/people")).json()[0]["voiceprints"] == []


async def test_find_in_past_recordings_suggests_without_renaming(sp, wav):
    first, second = seed(sp, wav), seed(sp, wav)
    await run(sp, first)
    await run(sp, second)
    p = await person(sp, "Sara")           # not "me": a voice saved for the owner re-matches past recordings by itself
    await sp.client.patch(f"/api/people/{p['id']}", json={"consent": True})
    url = f"/api/people/{p['id']}/match"
    r = await sp.client.post(url)
    assert r.status_code == 409 and r.json()["code"] == "no_voiceprint"
    sp.svc.speakers.engine.sample_speech = 12.0
    assert (await sp.client.post(f"/api/people/{p['id']}/voiceprints/sample", files=sample(wav))).status_code == 201
    r = await sp.client.post(url)
    assert r.status_code == 200 and "centroid" not in r.text and "vec" not in r.text
    found = r.json()["matches"]
    assert sorted((m["job_id"], m["key"]) for m in found) == sorted([(first, "s1"), (second, "s1")])
    assert all(m["score"] == pytest.approx(1.0, abs=1e-3) and m["person"] is None and m["name"] == "Speaker 1"
               for m in found)
    assert [x["name"] for x in await speakers(sp, first)] == ["Speaker 1", "Speaker 2"]      # nothing was renamed
    # the owner's click = the existing link route; that speaker then drops out of the suggestions
    r = await sp.client.patch(f"/api/jobs/{first}/speakers/s1", json={"person_id": p["id"]})
    assert r.status_code == 200
    assert [m["job_id"] for m in (await sp.client.post(url)).json()["matches"]] == [second]
    # another embedding model never matches
    sp.svc.db.execute("UPDATE job_speakers SET model='other' WHERE job_id=?", (second,))
    assert (await sp.client.post(url)).json()["matches"] == []
    await sp.client.patch(f"/api/people/{p['id']}", json={"consent": False})
    assert (await sp.client.post(url)).json()["code"] == "no_consent"


async def test_speaker_and_voiceprint_clips(sp, wav, stereo):
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 2.5, "A"), (2.5, 3.0, "B")]})
    jid = seed(sp, wav)
    await run(sp, jid)
    r = await sp.client.get(f"/api/jobs/{jid}/speakers/s1/clip")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and len(r.content) > 200
    p = await person(sp, "Sara", is_me=True)
    sp.svc.db.execute("UPDATE job_speakers SET talk_sec=9 WHERE job_id=?", (jid,))         # the fake turns are short
    r = await sp.client.post(f"/api/people/{p['id']}/voiceprints", json={"job_id": jid, "key": "s1"})
    assert r.status_code == 201, r.text
    vid = r.json()["voiceprints"][0]["id"]
    r = await sp.client.get(f"/api/people/{p['id']}/voiceprints/{vid}/clip")
    assert r.status_code == 200 and len(r.content) > 200
    assert (await sp.client.get(f"/api/jobs/{jid}/speakers/zz/clip")).status_code == 404
    assert (await sp.client.get(f"/api/people/{p['id']}/voiceprints/nope/clip")).status_code == 404
    # a call: the others lane is cut from the right channel
    sp.svc.speakers.engine = FakeEngine({"others": [(0.0, 2.5, "A")]})
    call = seed(sp, stereo, SEGS[:1], channels=2)
    await run(sp, call)
    assert (await sp.client.get(f"/api/jobs/{call}/speakers/s1/clip")).status_code == 200
    # the audio is gone: 404 for both clips; a sample voiceprint has no source clip
    os.remove(sp.svc.store.row(jid)["audio_path"])
    r = await sp.client.get(f"/api/jobs/{jid}/speakers/s1/clip")
    assert r.status_code == 404 and r.json()["code"] == "audio_gone"
    assert (await sp.client.get(f"/api/people/{p['id']}/voiceprints/{vid}/clip")).status_code == 404
    sp.svc.speakers.engine.sample_speech = 12.0
    await sp.client.post(f"/api/people/{p['id']}/voiceprints/sample", files=sample(wav))
    voiceprints = (await sp.client.get("/api/people")).json()[0]["voiceprints"]
    sid = [v["id"] for v in voiceprints if v["source"] == "sample"][0]
    assert (await sp.client.get(f"/api/people/{p['id']}/voiceprints/{sid}/clip")).json()["code"] == "no_source"
