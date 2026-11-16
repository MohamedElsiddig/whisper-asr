"""P9 B1: notes and recordings — schema, the part-row trigger on every delete path, auto-create, `note_id` on job
creation, `Job.note`, Clear all `include_notes`, the `notes` change topic, no note text in logs."""
import asyncio
import os

import pytest

from test_change_feed import Sse
from test_imports import link, post_url, wait_job   # noqa: F401 - `link` is a fixture
from whisper_app import events, notes as notes_mod
from whisper_app.db import Database


@pytest.fixture
async def h(make_harness):
    return await make_harness()


def code(r):
    return r.json()["code"]


async def get_note(h, nid):
    r = await h.client.get(f"/api/notes/{nid}")
    return r.json() if r.status_code == 200 else None


async def job_note(h, wav, **form):
    """An upload that finishes, with the note the hook made for it. Returns (job id, note id)."""
    job = await h.wait_status((await h.upload(wav, **form))["id"])
    for _ in range(40):                       # the runner marks the job done just before on_complete runs auto_create
        row = h.svc.db.one("SELECT note_id FROM note_sources WHERE job_id=?", (job["id"],))
        if row:
            break
        await asyncio.sleep(0.05)
    return job["id"], row["note_id"] if row else None


def sql(h, text, *params):
    return h.svc.db.all(text, params)


# ---------------------------------------------------------------- schema
def test_schema_is_idempotent_and_an_old_db_ends_equal(tmp_path):
    def shape(db):
        return sorted((r["type"], r["name"]) for r in db.all("SELECT type, name FROM sqlite_master WHERE name LIKE 'note%'"))
    fresh = Database(str(tmp_path / "a.db"))
    notes_mod.Notes(fresh)
    first = shape(fresh)
    notes_mod.Notes(fresh)                                      # run again at the next start: nothing changes
    assert shape(fresh) == first
    old = Database(str(tmp_path / "b.db"))                      # a DB from before P9: only the old tables
    assert shape(old) == []
    notes_mod.Notes(old)
    assert shape(old) == first
    names = {n for _, n in first}
    assert {"notes", "note_folders", "note_sources", "note_versions", "note_ai", "note_chats", "note_chat_messages",
            "notes_fts", "note_sources_ad", "notes_ad"} <= names
    assert [r["id"] for r in old.all("SELECT id FROM note_folders ORDER BY position")] == ["personal", "meetings", "videos"]
    assert "jobs" not in {r["tbl_name"] for r in old.all("SELECT tbl_name FROM sqlite_master WHERE name LIKE 'note%'")}


def test_reseeding_never_overwrites_a_renamed_folder(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    n = notes_mod.Notes(db)
    n.update_folder("personal", {"name": "Home"})
    notes_mod.Notes(db)
    assert db.one("SELECT name FROM note_folders WHERE id='personal'")["name"] == "Home"


# ---------------------------------------------------------------- auto-create
async def test_a_finished_recording_gets_a_note_in_meetings(h, wav):
    job_id, nid = await job_note(h, wav)
    n = await get_note(h, nid)
    assert n["title"] == "New Recording" and n["folder_id"] == "meetings" and n["origin"] == "job" and n["body"] == ""
    assert [(p["id"], p["n"]) for p in n["jobs"]] == [(job_id, 1)] and n["lang"] == "ar"
    assert n["total_sec"] and n["jobs"][0]["audio_available"] is True
    job = (await h.client.get(f"/api/jobs/{job_id}")).json()
    assert job["note"] == {"id": nid, "title": "New Recording", "part": 1, "parts": 1, "in_trash": False}


async def test_the_switch_off_makes_no_note(h, wav, monkeypatch):
    calls = []
    real = h.svc.notes.auto_create
    monkeypatch.setattr(h.svc.notes, "auto_create", lambda jid: (calls.append(jid), real(jid)))
    assert (await h.client.get("/api/settings")).json()["notes_auto_create"] is True
    r = await h.client.put("/api/settings", json={"notes_auto_create": False})
    assert r.json()["notes_auto_create"] is False
    assert (await h.client.put("/api/settings", json={"notes_auto_create": "no"})).status_code == 422
    assert (await h.client.put("/api/settings", json={"notes_auto_create": None})).status_code == 422
    _, nid = await job_note(h, wav)
    for _ in range(40):                       # prove the hook ran (and made nothing), not that it has not run yet
        if calls:
            break
        await asyncio.sleep(0.05)
    assert calls and nid is None and sql(h, "SELECT 1 FROM notes") == []


@pytest.mark.parametrize("source,folder", [("record", "meetings"), ("upload", "meetings"), ("link", "videos"),
                                           ("dictation", None), ("api", None), ("mcp", None), ("homeassistant", None),
                                           ("compare", None)])
async def test_auto_create_per_source(h, source, folder):
    jid = h.svc.store.create(filename="Weekly sync.m4a", source=source, size_bytes=1, audio_sec=5.0, language_req="en",
                             prompt="", audio_path=None, audio_mime=None)
    h.svc.notes.auto_create(jid)
    row = h.svc.db.one("SELECT n.title, n.folder_id FROM note_sources s JOIN notes n ON n.id=s.note_id WHERE s.job_id=?", (jid,))
    if folder is None:
        assert row is None
    else:
        assert (row["title"], row["folder_id"]) == ("Weekly sync", folder)
        h.svc.notes.auto_create(jid)                                              # once only
        assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 1


async def test_a_job_whose_note_is_in_trash_gets_no_new_note(h, wav):
    job_id, nid = await job_note(h, wav)
    await h.client.delete(f"/api/notes/{nid}")
    h.svc.notes.auto_create(job_id)                                               # neither attaches nor makes a note
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 1
    job = (await h.client.get(f"/api/jobs/{job_id}")).json()
    assert job["note"]["in_trash"] is True and job["note"]["id"] == nid           # Trash keeps the part


async def test_add_to_notes_and_job_has_note(h, wav):
    await h.client.put("/api/settings", json={"notes_auto_create": False})
    job = await h.wait_status((await h.upload(wav))["id"])
    r = await h.client.post("/api/notes", json={"job_id": job["id"]})
    assert r.status_code == 201 and r.json()["folder_id"] == "meetings" and r.json()["origin"] == "job"
    assert r.json()["title"] == "New Recording" and len(r.json()["jobs"]) == 1
    again = await h.client.post("/api/notes", json={"job_id": job["id"]})
    assert again.status_code == 409 and code(again) == "job_has_note"
    assert again.json()["note_id"] == r.json()["id"] and again.json()["in_trash"] is False
    await h.client.delete(f"/api/notes/{r.json()['id']}")
    again = await h.client.post("/api/notes", json={"job_id": job["id"]})
    assert again.json()["in_trash"] is True


# ---------------------------------------------------------------- the trigger, on all three delete paths
async def _two_notes(h, wav):
    """j1: an untouched auto note. j2: a note the owner wrote in. Returns ((job, note), (job, note))."""
    a, b = await job_note(h, wav), await job_note(h, wav)
    await h.client.patch(f"/api/notes/{b[1]}", json={"body": "my own words"})
    return a, b


async def _expect_after_job_delete(h, a, b):
    assert await get_note(h, a[1]) is None                                           # untouched: goes with the recording
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes_fts WHERE note_id=?", (a[1],))["n"] == 0
    kept = await get_note(h, b[1])
    assert kept["body"] == "my own words" and kept["jobs"] == [] and kept["recording_deleted_at"]
    assert kept["part_deleted_at"] is None                                           # no other part: the last-part rule
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes_fts WHERE note_id=?", (b[1],))["n"] == 1
    assert sql(h, "SELECT 1 FROM note_sources") == []


async def test_trigger_history_delete(h, wav):
    a, b = await _two_notes(h, wav)
    for jid, _ in (a, b):
        assert (await h.client.delete(f"/api/jobs/{jid}")).status_code == 204          # JobStore.delete
    await _expect_after_job_delete(h, a, b)


async def test_trigger_retention_sweep(h, wav):
    a, b = await _two_notes(h, wav)
    h.svc.db.set_setting("transcript_retention_days", 0)
    swept = h.svc.sweep_now()                                                        # retention -> JobService.delete
    assert set(swept["transcripts"]) == {a[0], b[0]}
    await _expect_after_job_delete(h, a, b)


@pytest.mark.parametrize("edit", ["rename", "pin", "move", "restore", "version", "summary"])
@pytest.mark.parametrize("path", ["delete", "retention", "clear"])
async def test_a_touched_empty_auto_note_survives_its_recording(h, wav, path, edit):
    jid, nid = await job_note(h, wav)
    if edit == "rename":
        await h.client.patch(f"/api/notes/{nid}", json={"title": "Renamed"})
    elif edit == "pin":
        await h.client.patch(f"/api/notes/{nid}", json={"pinned": True})
    elif edit == "move":
        await h.client.patch(f"/api/notes/{nid}", json={"folder_id": "personal"})
    elif edit == "restore":
        await h.client.delete(f"/api/notes/{nid}")
        await h.client.post(f"/api/notes/{nid}/restore")
    elif edit == "version":
        h.svc.db.execute("INSERT INTO note_versions(note_id, n, title, body, created_at) VALUES(?,1,'t','',?)", (nid, notes_mod.now_iso()))
    else:
        h.svc.db.execute("INSERT INTO note_ai(note_id, kind, lang, status, created_at) VALUES(?,?,?,?,?)", (nid, "summary", "auto", "done", notes_mod.now_iso()))
    if path == "delete":
        await h.client.delete(f"/api/jobs/{jid}")
    elif path == "retention":
        h.svc.db.set_setting("transcript_retention_days", 0)
        h.svc.sweep_now()
    else:
        await _clear(h)
    n = await get_note(h, nid)
    assert n is not None and n["recording_deleted_at"] and n["jobs"] == []


async def test_trigger_clear_all_history_keeps_notes_by_default(h, wav):
    a, b = await _two_notes(h, wav)
    await _clear(h)                                                                  # the batch DELETE in history.py
    assert sql(h, "SELECT 1 FROM jobs") == []
    await _expect_after_job_delete(h, a, b)


async def test_part_deleted_marks_the_note_and_remove_from_note_does_not(h, wav):
    j1, nid = await job_note(h, wav)
    await h.client.patch(f"/api/notes/{nid}", json={"body": "mine"})                 # not untouched: it survives its parts
    j2 = (await h.wait_status((await h.upload(wav, note_id=nid))["id"]))["id"]
    n = await get_note(h, nid)
    assert [p["id"] for p in n["jobs"]] == [j1, j2] and [p["n"] for p in n["jobs"]] == [1, 2]
    await h.client.delete(f"/api/jobs/{j1}")                                         # the recording is gone, part 2 stays
    n = await get_note(h, nid)
    assert [(p["id"], p["n"]) for p in n["jobs"]] == [(j2, 1)]                       # renumbered
    assert n["part_deleted_at"] and n["recording_deleted_at"] is None
    # "Remove from this note" (S8) is a plain delete of the row while the job lives: never sets part_deleted_at
    j3 = (await h.wait_status((await h.upload(wav, note_id=nid))["id"]))["id"]
    h.svc.db.execute("UPDATE notes SET part_deleted_at=NULL WHERE id=?", (nid,))
    h.svc.db.execute("DELETE FROM note_sources WHERE job_id=?", (j3,))
    assert (await get_note(h, nid))["part_deleted_at"] is None
    assert h.svc.db.one("SELECT 1 FROM jobs WHERE id=?", (j3,)) is not None
    h.svc.db.execute("DELETE FROM note_sources WHERE job_id=?", (j2,))               # the last part, job still alive
    n = await get_note(h, nid)
    assert n["recording_deleted_at"] and n["part_deleted_at"] is None and n["jobs"] == []


async def test_attaching_a_part_clears_both_marks(h, wav):
    j1, nid = await job_note(h, wav)
    await h.client.patch(f"/api/notes/{nid}", json={"body": "text"})
    await h.client.delete(f"/api/jobs/{j1}")
    assert (await get_note(h, nid))["recording_deleted_at"]
    h.svc.db.execute("UPDATE notes SET part_deleted_at='2026-01-01T00:00:00.000Z' WHERE id=?", (nid,))
    await h.wait_status((await h.upload(wav, note_id=nid))["id"])
    n = await get_note(h, nid)
    assert n["recording_deleted_at"] is None and n["part_deleted_at"] is None and len(n["jobs"]) == 1


async def test_deleting_a_note_never_deletes_its_recordings(h, wav):
    j1, nid = await job_note(h, wav)
    await h.client.delete(f"/api/notes/{nid}", params={"forever": 1})
    job = (await h.client.get(f"/api/jobs/{j1}")).json()
    assert job["status"] == "done" and job["note"] is None and os.path.exists(h.svc.store.row(j1)["audio_path"])


# ---------------------------------------------------------------- Clear all: include_notes
async def _clear(h, **body):
    r = await h.client.post("/api/history/clear", json={"confirm": True, **body})
    assert r.status_code == 202, r.text
    await asyncio.wait_for(h.svc.history.wait(), 60)
    # a clear that ended "failed" (a job still live, a timeout) must say why, not surface as a notes assertion
    assert h.svc.history._state == "done", h.svc.history._error


async def test_clear_all_with_include_notes_empties_every_notes_table(h, wav):
    a, b = await _two_notes(h, wav)
    fid = (await h.client.post("/api/notes/folders", json={"name": "Work"})).json()["id"]
    await h.client.patch(f"/api/notes/{b[1]}", json={"folder_id": fid})
    now = notes_mod.now_iso()
    h.svc.db.execute("INSERT INTO note_ai(note_id, kind, lang, status, created_at) VALUES(?,?,?,?,?)", (b[1], "summary", "auto", "done", now))
    h.svc.db.execute("INSERT INTO note_chats(id, note_id, folder_id, title, created_at, updated_at) VALUES('c1',?,NULL,'',?,?)", (b[1], now, now))
    h.svc.db.execute("INSERT INTO note_chats(id, note_id, folder_id, title, created_at, updated_at) VALUES('c2',NULL,NULL,'',?,?)", (now, now))
    h.svc.db.execute("INSERT INTO note_chat_messages(id, chat_id, role, text, status, created_at) VALUES('m1','c2','user','q','done',?)", (now,))
    summary = (await h.client.get("/api/history/summary")).json()
    assert summary["notes"] == 2
    await _clear(h, include_notes=True)
    for table in ("notes", "note_sources", "note_versions", "note_ai", "note_chats", "note_chat_messages", "notes_fts"):
        assert sql(h, f"SELECT 1 FROM {table}") == [], table
    assert [r["id"] for r in sql(h, "SELECT id FROM note_folders ORDER BY position")] == ["personal", "meetings", "videos"]
    assert (await h.client.get("/api/history/summary")).json()["notes"] == 0


async def test_include_notes_defaults_to_false_and_is_strict(h, wav):
    a, b = await _two_notes(h, wav)
    assert (await h.client.post("/api/history/clear", json={"confirm": True, "include_notes": "yes"})).status_code == 422
    assert (await h.client.post("/api/history/clear", json={"confirm": True, "include_notes": 1})).status_code == 422
    await _clear(h, include_notes=False)
    assert (await get_note(h, b[1]))["body"] == "my own words"


# ---------------------------------------------------------------- note_id on job creation
def files(h):
    return sorted(os.listdir(h.svc.uploads))


async def test_note_id_refusals_create_no_job_and_store_no_audio(h, wav):
    _, nid = await job_note(h, wav)
    await h.client.put("/api/settings", json={"notes_auto_create": False})
    jobs_before, files_before = sql(h, "SELECT id FROM jobs"), files(h)
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"note_id": "01NOSUCHNOTE"})
    assert r.status_code == 404 and code(r) == "note_not_found"
    await h.client.delete(f"/api/notes/{nid}")
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"note_id": nid})
    assert r.status_code == 409 and code(r) == "note_in_trash"
    assert sql(h, "SELECT id FROM jobs") == jobs_before and files(h) == files_before
    assert not [n for n in os.listdir(h.svc.uploads) if n.startswith(".upload-")]


async def test_a_job_started_into_a_note_is_its_next_part_and_makes_no_note(h, wav):
    j1, nid = await job_note(h, wav)
    j2 = (await h.upload(wav, note_id=nid, source="record"))["id"]
    await h.wait_status(j2)
    assert sql(h, "SELECT COUNT(*) AS n FROM notes")[0]["n"] == 1                    # the auto-create hook skipped it
    assert (await h.client.get(f"/api/jobs/{j2}")).json()["note"] == {"id": nid, "title": "New Recording", "part": 2,
                                                                       "parts": 2, "in_trash": False}
    assert (await h.client.get(f"/api/jobs/{j1}")).json()["note"]["parts"] == 2
    assert sql(h, "SELECT position FROM note_sources WHERE job_id=?", j2)[0]["position"] == 1


async def test_a_link_started_into_a_note_and_its_refusals(h, wav, link):
    j1, nid = await job_note(h, wav)
    before = sql(h, "SELECT id FROM jobs")
    r = await post_url(h, note_id="nope")
    assert r.status_code == 404 and r.json()["code"] == "note_not_found"
    await h.client.put("/api/settings", json={"notes_auto_create": False})
    r = await post_url(h, note_id=nid)
    assert r.status_code == 201, r.text
    await wait_job(h, r.json()["id"], ("done",))
    assert (await h.client.get(f"/api/jobs/{r.json()['id']}")).json()["note"]["part"] == 2
    await h.client.delete(f"/api/notes/{nid}")
    r = await post_url(h, note_id=nid)
    assert r.status_code == 409 and r.json()["code"] == "note_in_trash"
    assert len(sql(h, "SELECT id FROM jobs")) == len(before) + 1                    # only the accepted one


# ---------------------------------------------------------------- Job.note on lists: one query
async def test_job_note_on_the_list_is_one_joined_query(h, wav):
    for _ in range(4):
        await job_note(h, wav)
    seen = []
    h.svc.db.conn.set_trace_callback(seen.append)
    try:
        items = (await h.client.get("/api/jobs")).json()["items"]
    finally:
        h.svc.db.conn.set_trace_callback(None)
    assert len(items) == 4 and all(i["note"]["parts"] == 1 for i in items)
    assert len([s for s in seen if "note_sources" in s]) == 1


async def test_job_note_is_null_without_a_note_and_not_on_sse_events(h, wav):
    await h.client.put("/api/settings", json={"notes_auto_create": False})
    job = await h.wait_status((await h.upload(wav))["id"])
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["note"] is None
    assert (await h.client.get("/api/jobs")).json()["items"][0]["note"] is None
    assert "note" not in h.svc.store.public(job["id"])                                # runner.publish payloads (SSE) have none


# ---------------------------------------------------------------- change topic, logs
async def test_the_notes_topic_hears_writes_and_recording_deletes(h, wav):
    assert "notes" in events.TOPICS
    async with Sse(h.app) as sse:
        r = await h.client.post("/api/notes", json={"title": "SECRET TITLE", "body": "SECRET BODY"})
        await sse.until(lambda: sse.changes("notes"))
        n = len(sse.changes("notes"))
        await asyncio.sleep(0.4)
        await h.client.patch(f"/api/notes/{r.json()['id']}", json={"body": "SECRET TWO"})
        await sse.until(lambda: len(sse.changes("notes")) > n)
        n = len(sse.changes("notes"))
        await asyncio.sleep(0.4)
        job_id, _ = await job_note(h, wav)
        await sse.until(lambda: len(sse.changes("notes")) > n)
        n = len(sse.changes("notes"))
        await asyncio.sleep(0.4)
        await h.client.delete(f"/api/jobs/{job_id}")                                 # a trigger edited a note: still heard
        await sse.until(lambda: len(sse.changes("notes")) > n)
        assert "SECRET" not in sse.raw + sse._consumed


async def test_no_note_text_in_the_log(h, wav, caplog):
    caplog.set_level("DEBUG")
    r = await h.client.post("/api/notes", json={"title": "SECRET TITLE", "body": "SECRET BODY"})
    nid = r.json()["id"]
    await h.client.patch(f"/api/notes/{nid}", json={"body": "SECRET TWO"})
    await h.client.delete(f"/api/notes/{nid}")
    await h.client.delete(f"/api/notes/{nid}", params={"forever": 1})
    await h.client.post("/api/notes", json={"title": "x" * 300})
    assert "SECRET" not in caplog.text
