"""P3.5 marks: upload field, PATCH, exports (txt timestamps, srt, vtt, json), the documents user message, and the
prompts' `default_changed` flag (standing rule: document prompts follow the features)."""
import json

import pytest

from whisper_app.docs_gen import prompt_store
from whisper_app.docs_gen.prompt_store import PromptStore, default_hash
from whisper_app.docs_gen.prompts import DEFAULT_TASK
from whisper_app.jobs import MarksInvalid, parse_marks

SEGS = [{"start": 1.0, "end": 4.0, "text": "We start with the budget."},
        {"start": 4.0, "end": 9.5, "text": "Sami will send the numbers by Friday."},
        {"start": 75.0, "end": 80.0, "text": "Next topic."}]
MARKS = [{"t": 70.2, "note": "pricing  decision\n(check)"}, {"t": 5.0, "note": "Sami owns this"},
         {"t": 0.5, "note": ""}]


def done_job(h, marks=MARKS, segs=SEGS):
    jid = h.svc.store.create(filename="Call 1.webm", source="record", size_bytes=1, audio_sec=90, language_req="en",
                             prompt="", audio_path="/nonexistent", audio_mime="audio/webm", marks=parse_marks(marks))
    h.svc.store.reset_chunks(jid, [0, 90 * 16000])
    h.svc.store.append_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segs)], 1, 1.0, "en", 0.99)
    h.svc.store.finish(jid)
    return jid


def test_parse_marks_validates_sorts_and_flattens():
    assert parse_marks(json.dumps(MARKS)) == [{"t": 0.5, "note": ""}, {"t": 5.0, "note": "Sami owns this"},
                                              {"t": 70.2, "note": "pricing decision (check)"}]
    assert parse_marks(None) == [] and parse_marks("[]") == []
    assert parse_marks([{"t": 3}]) == [{"t": 3.0, "note": ""}]
    for bad in ("{", "{}", [{"t": -1}], [{"t": "5"}], [{"t": True}], [{"note": "x"}], [{"t": 1, "note": 5}],
                [{"t": 1, "note": "x" * 501}], [1], [{"t": 1}] * 501):
        with pytest.raises(MarksInvalid):
            parse_marks(bad)


async def test_upload_with_marks_and_patch(h, wav):
    job = await h.upload(wav, marks=json.dumps(MARKS), source="record")
    assert [m["t"] for m in job["marks"]] == [0.5, 5.0, 70.2]
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("x.wav", f, "audio/wav")}, data={"marks": "not json"})
    assert r.status_code == 422 and "marks" in r.json()["error"]
    r = await h.client.patch(f"/api/jobs/{job['id']}", json={"marks": [{"t": 2, "note": "new"}]})
    assert r.status_code == 200 and r.json()["marks"] == [{"t": 2.0, "note": "new"}]
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["marks"] == [{"t": 2.0, "note": "new"}]
    assert (await h.client.patch(f"/api/jobs/{job['id']}", json={"marks": [{"t": -2}]})).status_code == 422
    assert (await h.client.patch(f"/api/jobs/{job['id']}", json={"marks": "x"})).status_code == 422
    assert (await h.client.patch("/api/jobs/nope", json={"marks": []})).status_code == 404
    r = await h.client.patch(f"/api/jobs/{job['id']}", json={"marks": []})
    assert r.json()["marks"] == []
    plain = await h.upload(wav)
    assert plain["marks"] == []


async def test_retry_keeps_marks(h, wav):
    job = await h.upload(wav, marks=json.dumps(MARKS))
    await h.wait_status(job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 201 and len(r.json()["marks"]) == 3


async def test_exports_with_marks(h):
    jid = done_job(h)
    get = lambda q: h.client.get(f"/api/jobs/{jid}/export.{q}")  # noqa: E731
    txt = (await get("txt?timestamps=1")).text
    assert txt.splitlines()[3:] == [
        "[00:00] ⚑", "[00:01] We start with the budget.", "[00:04] Sami will send the numbers by Friday.",
        "[00:05] ⚑ Sami owns this", "[01:10] ⚑ pricing decision (check)", "[01:15] Next topic."]
    assert "⚑" not in (await get("txt")).text                     # plain text: speech only
    srt = (await get("srt")).text
    assert "4\n00:00:05,000 --> 00:00:07,000\n⚑ Sami owns this\n" in srt
    assert srt.startswith("1\n00:00:00,500 --> 00:00:02,500\n⚑\n") and "6\n00:01:15,000" in srt
    vtt = (await get("vtt")).text
    assert "00:01:10.200 --> 00:01:12.200\n⚑ pricing decision (check)\n" in vtt
    data = json.loads((await get("json")).text)
    assert data["marks"][1] == {"t": 5.0, "note": "Sami owns this"} and len(data["segments"]) == 3


async def test_documents_user_message_interleaves_marks(h):
    jid = done_job(h)
    msg = h.svc.docs.user_message(h.svc.store.row(jid), "srs")
    body = msg.split("<transcript>\n", 1)[1].split("</transcript>")[0].splitlines()
    assert body == ["[MARK 00:00]", "[00:01] We start with the budget.",
                    "[00:04] Sami will send the numbers by Friday.", "[MARK 00:05] Sami owns this",
                    "[MARK 01:10] pricing decision (check)", "[01:15] Next topic."]
    no_marks = done_job(h, marks=[])
    assert "[MARK" not in h.svc.docs.user_message(h.svc.store.row(no_marks), "translation")


def test_part_marks_cover_gaps_between_parts():
    from whisper_app.docs_gen.service import DocumentService
    segs = [{"start": 0.0}, {"start": 3000.0}, {"start": 3700.0}, {"start": 7000.0}]
    plan = [(0, 2), (2, 4)]
    marks = [{"t": 0.0}, {"t": 3500.0}, {"t": 3699.9}, {"t": 3700.0}, {"t": 9000.0}]
    assert [m["t"] for m in DocumentService.part_marks(marks, segs, plan, 1)] == [0.0, 3500.0, 3699.9]
    assert [m["t"] for m in DocumentService.part_marks(marks, segs, plan, 2)] == [3700.0, 9000.0]


async def test_mcp_timestamps_carry_marks(h):
    jid = done_job(h)
    from whisper_app.mcp_tools import LocalBackend
    b = LocalBackend(h.svc)
    assert "[00:05] ⚑ Sami owns this" in await b._get_transcript(job_id=jid, format="timestamps", ctx=None)
    assert "⚑ Sami owns this" in await b._get_transcript(job_id=jid, format="srt", ctx=None)


# ---------------------------------------------------------------- prompts: default_changed
async def test_default_changed_when_defaults_move_under_an_edit(h, monkeypatch):
    c = h.client
    lst = {p["kind"]: p for p in (await c.get("/api/prompts")).json()}
    assert lst["srs"]["default_changed"] is False and lst["srs"]["default_text"] is None
    await c.put("/api/prompts/srs", json={"text": DEFAULT_TASK["srs"] + "\nOwner rule."})
    assert {p["kind"]: p for p in (await c.get("/api/prompts")).json()}["srs"]["default_changed"] is False
    new_default = DEFAULT_TASK["srs"] + "\nMarks rule."
    monkeypatch.setitem(prompt_store.DEFAULT_TASK, "srs", new_default)      # a later release ships a new default
    lst = {p["kind"]: p for p in (await c.get("/api/prompts")).json()}
    assert lst["srs"]["default_changed"] is True and lst["srs"]["default_text"] == new_default
    assert lst["srs"]["text"].endswith("Owner rule.")                       # the owner's text stays in use
    assert lst["translation"]["default_changed"] is False                   # not edited: follows the default
    r = (await c.post("/api/prompts/srs/reset")).json()                      # "Use new default"
    assert r["default_changed"] is False and r["text"] == new_default and r["is_default"] is True


def test_edits_saved_before_tracking_are_backfilled(tmp_path):
    from whisper_app.db import Database
    db = Database(str(tmp_path / "a.db"))
    db.execute("CREATE TABLE prompts (kind TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT NOT NULL)")
    db.execute("INSERT INTO prompts VALUES('srs', 'my edit', '2026-10-01T00:00:00Z')")
    store = PromptStore(db)
    assert db.one("SELECT base_default FROM prompts WHERE kind='srs'")["base_default"] == default_hash("srs")
    assert store.get("srs")["default_changed"] is False and store.get("srs")["text"] == "my edit"
