"""P9 S8 backend: DELETE /api/notes/{id}/jobs/{job_id} (Remove from this note), Job.note.part after removals,
counts, and the part_removed stale reason. Starting a job into a note is in test_notes.py."""
import copy

import pytest

from test_notes import code, get_note, job_note, sql
from test_notes_summary import GOOD, SEGS, model, note_for, read, write
from test_speakers import seed
from whisper_app import notes as notes_mod


@pytest.fixture
async def h(make_harness):
    return await make_harness()


async def two_parts(h, wav, body="mine"):
    j1, nid = await job_note(h, wav)
    if body:
        await h.client.patch(f"/api/notes/{nid}", json={"body": body})
    j2 = (await h.wait_status((await h.upload(wav, note_id=nid, source="record"))["id"]))["id"]
    return nid, j1, j2


async def test_remove_part_keeps_the_job_without_a_note_and_renumbers(h, wav):
    nid, j1, j2 = await two_parts(h, wav)
    j3 = (await h.wait_status((await h.upload(wav, note_id=nid))["id"]))["id"]
    r = await h.client.delete(f"/api/notes/{nid}/jobs/{j2}")
    assert r.status_code == 200
    n = r.json()
    assert [(p["id"], p["n"]) for p in n["jobs"]] == [(j1, 1), (j3, 2)]
    assert n["part_deleted_at"] is None and n["recording_deleted_at"] is None       # remove is not a deletion
    assert (await h.client.get(f"/api/jobs/{j2}")).json()["note"] is None           # stays in History, no note
    note3 = (await h.client.get(f"/api/jobs/{j3}")).json()["note"]
    assert (note3["part"], note3["parts"]) == (2, 2)                                # numbering after the removal
    assert [p["id"] for p in (await h.client.get("/api/notes")).json()["items"][0]["jobs"]] == [j1, j3]


async def test_the_removed_job_never_gets_an_auto_note(h, wav):
    nid, j1, j2 = await two_parts(h, wav)
    await h.client.delete(f"/api/notes/{nid}/jobs/{j2}")
    h.svc.notes.auto_create(j2)                                   # the hook again (a re-run)
    assert sql(h, "SELECT 1 FROM note_sources WHERE job_id=?", j2) == []
    notes_mod.Notes(h.svc.db)                                     # a restart re-opens the same DB: the marker is stored
    h.svc.notes.auto_create(j2)
    assert sql(h, "SELECT COUNT(*) AS n FROM notes")[0]["n"] == 1
    r = await h.client.post("/api/notes", json={"job_id": j2})    # Add to notes still works for it (a new note)
    assert r.status_code == 201 and [p["id"] for p in r.json()["jobs"]] == [j2]


async def test_removing_the_last_part(h, wav):
    nid, j1, j2 = await two_parts(h, wav)                          # edited note: kept, recording_deleted_at set
    await h.client.delete(f"/api/notes/{nid}/jobs/{j1}")
    r = await h.client.delete(f"/api/notes/{nid}/jobs/{j2}")
    assert r.status_code == 200 and r.json()["jobs"] == []
    assert r.json()["recording_deleted_at"] and r.json()["part_deleted_at"] is None
    j3, auto = await job_note(h, wav)                              # untouched auto note: goes with it -> 204
    r = await h.client.delete(f"/api/notes/{auto}/jobs/{j3}")
    assert r.status_code == 204 and await get_note(h, auto) is None
    assert (await h.client.get(f"/api/jobs/{j3}")).json()["note"] is None
    assert sql(h, "SELECT COUNT(*) AS n FROM notes")[0]["n"] == 1


async def test_remove_part_errors(h, wav):
    nid, j1, j2 = await two_parts(h, wav)
    r = await h.client.delete("/api/notes/nope/jobs/" + j1)
    assert r.status_code == 404 and code(r) == "note_not_found"
    r = await h.client.delete(f"/api/notes/{nid}/jobs/not-a-part")
    assert r.status_code == 404 and code(r) == "part_not_found"
    oj, _ = await job_note(h, wav)                                  # a part of ANOTHER note
    r = await h.client.delete(f"/api/notes/{nid}/jobs/{oj}")
    assert r.status_code == 404 and code(r) == "part_not_found"
    await h.client.delete(f"/api/notes/{nid}")                      # to Trash
    r = await h.client.delete(f"/api/notes/{nid}/jobs/{j1}")
    assert r.status_code == 409 and code(r) == "note_in_trash"
    assert len((await get_note(h, nid))["jobs"]) == 2               # nothing changed
    assert sql(h, "SELECT 1 FROM note_part_removed") == []
    await h.client.post(f"/api/notes/{nid}/restore")
    assert (await h.client.delete(f"/api/notes/{nid}/jobs/{j1}")).status_code == 200
    assert code(await h.client.delete(f"/api/notes/{nid}/jobs/{j1}")) == "part_not_found"


async def test_counts_and_total_length_follow_a_removal(h, wav):
    nid, j1, j2 = await two_parts(h, wav)
    item = (await h.client.get("/api/notes")).json()["items"][0]
    assert len(item["jobs"]) == 2 and item["total_sec"] == pytest.approx(sum(p["audio_sec"] for p in item["jobs"]))
    await h.client.delete(f"/api/notes/{nid}/jobs/{j1}")
    item = (await h.client.get("/api/notes")).json()["items"][0]
    assert len(item["jobs"]) == 1 and item["total_sec"] == pytest.approx(item["jobs"][0]["audio_sec"])
    assert "speakers" in item["jobs"][0]                             # 82-7: the per-part speaker count


async def test_summary_goes_stale_with_part_removed(h, wav):
    model(h, GOOD)
    nid, jid = await note_for(h, wav)
    jid2 = seed(h, wav, copy.deepcopy(SEGS))
    h.svc.db.execute("INSERT INTO note_sources(note_id, job_id, position, added_at) VALUES(?,?,1,'2026-11-12T00:00:00Z')",
                     (nid, jid2))
    await write(h, nid)
    assert (await read(h, nid))["stale"] is False
    assert (await h.client.delete(f"/api/notes/{nid}/jobs/{jid2}")).status_code == 200
    s = await read(h, nid)
    assert s["stale"] and s["stale_reasons"] == ["part_removed"]
