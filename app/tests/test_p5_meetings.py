"""P5 S2: source=meeting uploads, the meeting / attendee / action-item routes, exports and cleanup.
Invented names only (Alex Example, Sam Sample), example.com addresses, fake worker, no network."""
import asyncio
import json
import os
import subprocess

import pytest

from whisper_app.channels import rms_per_second, split_stereo
from whisper_app.meetings import norm, table_items
from whisper_app.runner import AUTO_RESTRICTED_SOURCES
from whisper_app.services import CLOUD_SOURCES

EVENT = {"ical_uid": "uid-1@example.com", "starts_at": "2026-11-10T10:00:00+01:00",
         "ends_at": "2026-11-10T10:45:00+01:00", "title": "Weekly sync",
         "organizer": {"name": "Alex Example", "email": "alex@example.com"},
         "attendees": [{"name": "Alex Example", "email": "alex@example.com", "response": "accepted"},
                       {"name": "Sam Sample", "email": "sam@example.com", "response": "tentative", "is_self": True}]}


async def post(h, wav, **form):
    with open(wav, "rb") as f:
        return await h.client.post("/api/jobs", files={"file": ("call.wav", f, "audio/wav")},
                                   data={"source": "meeting", **form})


async def meeting_job(h, wav, meeting=EVENT, **form):
    r = await post(h, wav, meeting=json.dumps({"platform": "teams", "detected_app": "Teams", "event": meeting}), **form)
    assert r.status_code == 201, r.text
    return r.json()


def uploads_left(h):
    return [n for n in os.listdir(h.svc.uploads) if n.startswith(".upload-")]


# ---------------------------------------------------------------- upload
async def test_meeting_upload_with_client_event(h, wav):
    job = await meeting_job(h, wav, recorded_at="2026-11-10T10:02:00+01:00")
    assert job["source"] == "meeting" and job["recorded_at"] == "2026-11-10T09:02:00Z"
    assert job["meeting"] == {"id": job["meeting"]["id"], "title": "Weekly sync", "platform": "teams",
                              "attendees": 2, "open_action_items": 0}
    m = (await h.client.get(f"/api/jobs/{job['id']}/meeting")).json()
    assert m["match"] == "client" and m["event"] == {"account_id": None, "uid": "uid-1@example.com"}
    assert m["starts_at"] == EVENT["starts_at"] and m["detected_app"] == "Teams"
    assert [(a["name"], a["email"], a["is_organizer"], a["is_self"], a["source"]) for a in m["attendees"]] == [
        ("Alex Example", "alex@example.com", True, False, "calendar"), ("Sam Sample", "sam@example.com", False, True, "calendar")]
    listed = (await h.client.get("/api/jobs", params={"source": "meeting"})).json()["items"]
    assert [j["id"] for j in listed] == [job["id"]] and listed[0]["meeting"]["attendees"] == 2
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["meeting"]["title"] == "Weekly sync"


async def test_meeting_without_event_leaves_match_null(h, wav):
    r = await post(h, wav, meeting=json.dumps({"title": "  Sync\x00 up\x07  ", "platform": "zoom"}))
    assert r.status_code == 201
    m = (await h.client.get(f"/api/jobs/{r.json()['id']}/meeting")).json()
    assert m["title"] == "Sync up" and m["match"] is None and m["event"] is None and m["attendees"] == []
    r = await post(h, wav)                                  # source=meeting, no field: an empty row, still matched
    assert r.json()["meeting"]["attendees"] == 0
    assert (await h.client.get(f"/api/jobs/{r.json()['id']}/meeting")).json()["match"] is None


@pytest.mark.parametrize("meeting", [
    "not json", "[]", '"x"', json.dumps({"title": 5}), json.dumps({"platform": "skype"}),
    json.dumps({"title": "x" * 201}), json.dumps({"event": []}),
    json.dumps({"event": {"attendees": [{"email": "a@example.com"}]}}),
    json.dumps({"event": {"attendees": [{"name": "A", "response": "maybe"}]}}),
    json.dumps({"event": {"attendees": [{"name": "A"}] * 301}}),
    json.dumps({"event": {"starts_at": "2026-11-10T10:00:00"}}),
    json.dumps({"event": {"starts_at": "soon"}}),
])
async def test_meeting_json_is_validated_and_nothing_is_stored(h, wav, meeting):
    r = await post(h, wav, meeting=meeting)
    assert r.status_code == 422, r.text
    assert (await h.client.get("/api/jobs")).json()["items"] == [] and uploads_left(h) == []


async def test_meeting_field_too_large_and_wrong_source(h, wav):
    big = json.dumps({"title": "x", "detected_app": "y" * 70_000})
    assert (await post(h, wav, meeting=big)).status_code == 400            # the form's own 64 KB field cap
    r = await post(h, wav, source="upload", meeting=json.dumps({"title": "x"}))
    assert r.status_code == 422 and "source=meeting" in r.json()["error"]
    assert uploads_left(h) == []


@pytest.mark.parametrize("bad", ["yesterday", "2026-11-10T10:00:00", "2026-13-40T10:00:00Z"])
async def test_recorded_at_must_be_iso_with_offset(h, wav, bad):
    r = await post(h, wav, recorded_at=bad)
    assert r.status_code == 422 and "recorded_at" in r.json()["error"]
    assert uploads_left(h) == []


def test_meeting_joins_the_cloud_routing_like_record():
    assert "meeting" in CLOUD_SOURCES and "meeting" in AUTO_RESTRICTED_SOURCES


# ---------------------------------------------------------------- file_others
def mono(path, freq, volume, dur):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}",
                    "-af", f"volume={volume}", "-ac", "1", "-ar", "16000", str(path)], check=True)
    return path


async def post_pair(h, mine, others, **form):
    with open(mine, "rb") as a, open(others, "rb") as b:
        return await h.client.post("/api/jobs", files={"file": ("me.wav", a, "audio/wav"),
                                                       "file_others": ("them.wav", b, "audio/wav")},
                                   data={"source": "meeting", "channels": "2", **form})


async def test_file_others_is_merged_to_stereo_you_left_others_right(h, tmp_path):
    mine, others = mono(tmp_path / "me.wav", 300, 1, 2), mono(tmp_path / "them.wav", 500, 0, 4)   # R silent, longer
    r = await post_pair(h, mine, others)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["channels"] == 2 and 3.5 < job["audio_sec"] < 4.5            # padded to the longer side
    audio = (await h.client.get(f"/api/jobs/{job['id']}/audio")).content
    out = tmp_path / "merged.flac"
    out.write_bytes(audio)
    await split_stereo(str(out), str(tmp_path / "L.f32"), str(tmp_path / "R.f32"))
    assert rms_per_second(str(tmp_path / "L.f32"))[0] > 0.05 and rms_per_second(str(tmp_path / "R.f32")).max() < 0.01
    assert uploads_left(h) == []


async def test_file_others_refusals_store_nothing(h, tmp_path, wav):
    mine, others = mono(tmp_path / "me.wav", 300, 1, 1), mono(tmp_path / "them.wav", 500, 1, 1)
    r = await post_pair(h, mine, others, channels="1")
    assert r.status_code == 422 and "channels=2" in r.json()["error"]
    stereo = tmp_path / "st.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(mine), "-i", str(mine), "-filter_complex",
                    "join=inputs=2:channel_layout=stereo", str(stereo)], check=True)
    r = await post_pair(h, stereo, others)
    assert r.status_code == 422 and "mono" in r.json()["error"]
    r = await post_pair(h, mine, others, meeting="nope")
    assert r.status_code == 422
    assert (await h.client.get("/api/jobs")).json()["items"] == [] and uploads_left(h) == []
    assert [n for n in os.listdir(h.svc.uploads)] == []


# ---------------------------------------------------------------- meeting routes
async def test_meeting_put_delete_and_attendees(h, wav):
    job = await meeting_job(h, wav)
    base = f"/api/jobs/{job['id']}/meeting"
    r = await h.client.put(base, json={"title": " Renamed ", "platform": "meet"})
    assert r.status_code == 200 and r.json()["title"] == "Renamed" and r.json()["match"] == "manual"
    assert (await h.client.put(base, json={"platform": "icq"})).status_code == 422
    assert (await h.client.put(base, json={"nope": 1})).status_code == 422
    h.svc.meetings.event_lookup = None                      # S3 wires it; unset = calendars not available
    r = await h.client.put(base, json={"event": {"account_id": "a", "uid": "u", "starts_at": "2026-11-10T10:00:00Z"}})
    assert r.status_code == 409 and r.json()["code"] == "calendar_unavailable"
    r = await h.client.post(base + "/attendees", json={"name": "Riley Test", "email": "riley@example.com"})
    assert r.status_code == 201 and r.json()["source"] == "manual"
    rid = r.json()["id"]
    r = await h.client.patch(f"{base}/attendees/{rid}", json={"name": "Riley T."})
    assert r.json()["name"] == "Riley T."
    assert (await h.client.post(base + "/attendees", json={"name": "  "})).status_code == 422
    assert (await h.client.patch(f"{base}/attendees/nope", json={"name": "x"})).json()["code"] == "attendee_not_found"
    assert (await h.client.delete(f"{base}/attendees/{rid}")).status_code == 204
    assert len((await h.client.get(base)).json()["attendees"]) == 2
    assert (await h.client.delete(base)).status_code == 204
    assert (await h.client.get(base)).status_code == 404 and (await h.client.delete(base)).status_code == 404
    assert (await h.client.get("/api/jobs/nope/meeting")).json()["code"] == "job_not_found"


async def test_put_creates_a_meeting_and_event_lookup_links(h, wav):
    job = await h.upload(wav)
    base = f"/api/jobs/{job['id']}/meeting"
    assert (await h.client.put(base, json={"title": "Ad hoc"})).json()["match"] == "manual"
    ev = {"account_id": "acc", "uid": "u1", "starts_at": "2026-11-10T09:00:00Z", "ends_at": "2026-11-10T09:30:00Z",
          "title": "From calendar", "platform": "meet",
          "attendees": [{"name": "Alex Example", "email": "alex@example.com"}]}
    h.svc.meetings.event_lookup = lambda a, u, s: ev if (a, u, s) == ("acc", "u1", ev["starts_at"]) else None
    ref = {"account_id": "acc", "uid": "u1", "starts_at": ev["starts_at"]}
    await h.client.post(base + "/attendees", json={"name": "Manual Person"})
    r = await h.client.put(base, json={"event": ref})
    assert r.status_code == 200 and r.json()["title"] == "From calendar" and r.json()["event"] == {
        "account_id": "acc", "uid": "u1"}
    assert sorted(a["name"] for a in r.json()["attendees"]) == ["Alex Example", "Manual Person"]
    r = await h.client.put(base, json={"event": {**ref, "uid": "gone"}})
    assert r.status_code == 404 and r.json()["code"] == "event_not_found"


async def test_relinking_keeps_assignments_of_known_attendees(h, wav):
    job = await meeting_job(h, wav)
    m = (await h.client.get(f"/api/jobs/{job['id']}/meeting")).json()
    alex = m["attendees"][0]["id"]
    item = (await h.client.post(f"/api/jobs/{job['id']}/action-items", json={"text": "Send notes", "assignee_id": alex})).json()
    h.svc.meetings.link_event(job["id"], {**EVENT, "uid": "u", "attendees": [EVENT["attendees"][0]]}, "auto")
    got = (await h.client.get(f"/api/jobs/{job['id']}/action-items")).json()["items"]
    assert got[0]["id"] == item["id"] and got[0]["assignee_id"] == alex
    m = (await h.client.get(f"/api/jobs/{job['id']}/meeting")).json()
    assert m["match"] == "auto" and [a["name"] for a in m["attendees"]] == ["Alex Example"]


# ---------------------------------------------------------------- action items
async def test_action_item_crud(h, wav):
    job = await meeting_job(h, wav)
    jid = job["id"]
    sam = (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][1]["id"]
    r = await h.client.post(f"/api/jobs/{jid}/action-items", json={"text": " Draft the plan ", "assignee_id": sam,
                                                                    "due": "Fri", "t_sec": 61.5})
    assert r.status_code == 201
    it = r.json()
    assert it["text"] == "Draft the plan" and it["assignee_name"] == "Sam Sample" and it["status"] == "open"
    assert it["origin"] == "manual" and it["t_sec"] == 61.5 and it["position"] == 0 and it["done_at"] is None
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["meeting"]["open_action_items"] == 1
    r = await h.client.patch(f"/api/action-items/{it['id']}", json={"status": "done", "text": "Draft the plan v2"})
    assert r.json()["status"] == "done" and r.json()["done_at"] and r.json()["text"] == "Draft the plan v2"
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["meeting"]["open_action_items"] == 0
    r = await h.client.patch(f"/api/action-items/{it['id']}", json={"status": "open", "assignee_id": None, "position": 5})
    assert r.json()["done_at"] is None and r.json()["assignee_id"] is None and r.json()["position"] == 5
    for bad in ({"status": "maybe"}, {"text": " "}, {"assignee_id": "nope"}, {"t_sec": -1}, {"position": -1}, {"x": 1}):
        assert (await h.client.patch(f"/api/action-items/{it['id']}", json=bad)).status_code == 422, bad
    assert (await h.client.post(f"/api/jobs/{jid}/action-items", json={"text": "x", "assignee_id": "nope"})).status_code == 422
    assert (await h.client.post("/api/jobs/nope/action-items", json={"text": "x"})).status_code == 404
    assert (await h.client.patch("/api/action-items/nope", json={"text": "x"})).json()["code"] == "item_not_found"
    assert (await h.client.delete(f"/api/action-items/{it['id']}")).status_code == 204
    assert (await h.client.get(f"/api/jobs/{jid}/action-items")).json() == {"items": []}


async def test_deleting_an_attendee_unassigns_and_unlinking_keeps_items(h, wav):
    job = await meeting_job(h, wav)
    jid = job["id"]
    sam = (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][1]["id"]
    await h.client.post(f"/api/jobs/{jid}/action-items", json={"text": "Draft", "assignee_id": sam})
    assert (await h.client.delete(f"/api/jobs/{jid}/meeting/attendees/{sam}")).status_code == 204
    it = (await h.client.get(f"/api/jobs/{jid}/action-items")).json()["items"][0]
    assert it["assignee_id"] is None and it["assignee_name"] is None and it["text"] == "Draft"
    assert (await h.client.delete(f"/api/jobs/{jid}/meeting")).status_code == 204
    assert len((await h.client.get(f"/api/jobs/{jid}/action-items")).json()["items"]) == 1


async def test_cross_meeting_list(h, wav):
    a, b = await meeting_job(h, wav), await meeting_job(h, wav, {**EVENT, "ical_uid": "u2", "title": "Retro"})
    sam = (await h.client.get(f"/api/jobs/{a['id']}/meeting")).json()["attendees"][1]["id"]
    for i in range(3):
        await h.client.post(f"/api/jobs/{a['id']}/action-items", json={"text": f"A{i}", "assignee_id": sam if i == 0 else None})
        await asyncio.sleep(0.002)
    done = (await h.client.post(f"/api/jobs/{b['id']}/action-items", json={"text": "B0"})).json()
    await h.client.patch(f"/api/action-items/{done['id']}", json={"status": "done"})
    allx = (await h.client.get("/api/action-items")).json()
    assert [i["text"] for i in allx["items"]] == ["B0", "A2", "A1", "A0"]
    assert allx["items"][0]["meeting_title"] == "Retro" and allx["items"][1]["meeting_title"] == "Weekly sync"
    assert allx["items"][1]["meeting_date"] == EVENT["starts_at"]
    assert [i["text"] for i in (await h.client.get("/api/action-items", params={"status": "done"})).json()["items"]] == ["B0"]
    r = (await h.client.get("/api/action-items", params={"assignee": "sam sample", "status": "open"})).json()
    assert [i["text"] for i in r["items"]] == ["A0"]
    page = (await h.client.get("/api/action-items", params={"limit": 3})).json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    rest = (await h.client.get("/api/action-items", params={"limit": 3, "cursor": page["next_cursor"]})).json()
    assert [i["text"] for i in rest["items"]] == ["A0"] and rest["next_cursor"] is None
    for bad in ({"status": "x"}, {"limit": 0}, {"limit": 101}, {"cursor": "!!"}):
        assert (await h.client.get("/api/action-items", params=bad)).status_code == 422, bad


# ---------------------------------------------------------------- extract from the document
DOC = """<html><body><h1>Meeting Notes</h1>
<h2>3. Decisions</h2><table><tr><th>#</th><th>Decision</th></tr><tr><td>D-1</td><td>Ship it</td></tr></table>
<h2>5. Action items</h2>
<table><tr><th>#</th><th>Action</th><th>Owner</th><th>Due</th><th>Time ref</th></tr>
<tr><td>1</td><td>Send the &amp; budget</td><td>Alex Example</td><td>Fri</td><td><span class="range">12:05</span></td></tr>
<tr><td>2</td><td>Book a room</td><td>sam</td><td>—</td><td>1:02:03</td></tr>
<tr><td>3</td><td>Call the vendor</td><td>Morgan</td><td>-</td><td>—</td></tr>
<tr><td>4</td><td>Review the draft</td><td>—</td><td></td><td></td></tr>
<tr><td>5</td><td></td><td>Alex</td><td></td><td></td></tr></table>
<h2>6. Open questions</h2><table><tr><td>1</td><td>Not an action</td></tr></table></body></html>"""


def put_document(h, job_id, doc=DOC, doc_type="notes"):
    out = h.svc.docs.docs_dir(job_id)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "Meeting-Notes.html"), "w") as f:
        f.write(doc)
    h.svc.store.update(job_id, docs_type=doc_type,
                       docs_files=json.dumps([{"kind": "srs", "format": "html", "name": "Meeting-Notes.html"}]))


def test_table_parser_and_norm():
    rows = table_items(DOC)
    assert [(r["text"], r["owner"], r["due"], r["t_sec"]) for r in rows] == [
        ("Send the & budget", "Alex Example", "Fri", 725), ("Book a room", "sam", None, 3723),
        ("Call the vendor", "Morgan", None, None), ("Review the draft", None, None, None)]
    assert table_items("<h2>Notes</h2><table><tr><td>1</td><td>x</td></tr></table>") == []
    assert norm("  Send the BUDGET!  ") == norm("send the budget")


async def test_extract_matches_owners_dedupes_and_keeps_edits(h, wav):
    job = await meeting_job(h, wav)
    jid = job["id"]
    url = f"/api/jobs/{jid}/action-items/extract"
    assert (await h.client.post(url, json={"from": "document"})).json()["code"] == "no_document"
    assert (await h.client.post(url, json={"from": "notes"})).json()["code"] == "not_built"
    assert (await h.client.post(url, json={"from": "other"})).status_code == 422
    put_document(h, jid)
    r = await h.client.post(url, json={"from": "document"})
    assert r.status_code == 200 and (r.json()["added"], r.json()["kept"]) == (4, 0)
    items = r.json()["items"]
    assert [(i["text"], i["assignee_name"], i["due"], i["t_sec"], i["origin"]) for i in items] == [
        ("Send the & budget", "Alex Example", "Fri", 725, "document"), ("Book a room", "Sam Sample", None, 3723, "document"),
        ("Call the vendor (Morgan)", None, None, None, "document"), ("Review the draft", None, None, None, "document")]
    # an edited item is never overwritten and nothing is duplicated
    await h.client.patch(f"/api/action-items/{items[0]['id']}", json={"text": "Send the budget to finance", "status": "done"})
    await h.client.patch(f"/api/action-items/{items[1]['id']}", json={"assignee_id": None})
    r = await h.client.post(url, json={"from": "document"})
    assert (r.json()["added"], r.json()["kept"]) == (0, 4) and len(r.json()["items"]) == 4
    r = await h.client.post(url, json={"from": "document"})
    assert (r.json()["added"], r.json()["kept"]) == (0, 4)
    got = {i["id"]: i for i in (await h.client.get(f"/api/jobs/{jid}/action-items")).json()["items"]}
    assert got[items[0]["id"]]["text"] == "Send the budget to finance" and got[items[0]["id"]]["status"] == "done"
    assert got[items[1]["id"]]["assignee_id"] is None


async def test_extract_ambiguous_first_name_stays_unassigned(h, wav):
    ev = {**EVENT, "attendees": [{"name": "Sam Sample"}, {"name": "Sam Other"}]}
    job = await meeting_job(h, wav, ev)
    put_document(h, job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/action-items/extract", json={"from": "document"})
    booked = next(i for i in r.json()["items"] if i["text"].startswith("Book a room"))
    assert booked["assignee_id"] is None and booked["text"] == "Book a room (sam)"


async def test_extract_wrong_doc_type_and_no_meeting(h, wav):
    job = await h.upload(wav)                                          # a plain recording: items need no meeting
    put_document(h, job["id"], doc_type="srs")
    url = f"/api/jobs/{job['id']}/action-items/extract"
    assert (await h.client.post(url, json={"from": "document"})).json()["code"] == "no_document"
    h.svc.store.update(job["id"], docs_type="mixed")
    r = await h.client.post(url, json={"from": "document"})
    assert r.json()["added"] == 3 + 1 and all(i["assignee_id"] is None for i in r.json()["items"])


# ---------------------------------------------------------------- exports
async def test_exports_carry_names_and_action_items_never_emails(h, wav):
    job = await meeting_job(h, wav)
    jid = job["id"]
    await h.wait_status(jid)
    sam = (await h.client.get(f"/api/jobs/{jid}/meeting")).json()["attendees"][1]["id"]
    await h.client.post(f"/api/jobs/{jid}/action-items", json={"text": "Draft the plan", "assignee_id": sam, "due": "Fri"})
    txt = (await h.client.get(f"/api/jobs/{jid}/export.txt")).text
    assert txt.startswith("Meeting: Weekly sync\nDate: 2026-11-10 10:00\nAttendees: Alex Example, Sam Sample\n"
                          "Action items:\n- [ ] Draft the plan (Sam Sample, due Fri)\n\n")
    assert "example.com" not in txt
    assert "Meeting: Weekly sync" in (await h.client.get(f"/api/jobs/{jid}/export.txt", params={"timestamps": 1})).text
    raw = (await h.client.get(f"/api/jobs/{jid}/export.json")).text
    d = json.loads(raw)
    assert d["meeting"] == {"title": "Weekly sync", "starts_at": EVENT["starts_at"], "platform": "teams",
                            "attendees": ["Alex Example", "Sam Sample"],
                            "action_items": [{"text": "Draft the plan", "assignee": "Sam Sample", "status": "open", "due": "Fri"}]}
    assert "example.com" not in raw
    plain = await h.wait_status((await h.upload(wav))["id"])
    assert not (await h.client.get(f"/api/jobs/{plain['id']}/export.txt")).text.startswith("Meeting:")
    assert json.loads((await h.client.get(f"/api/jobs/{plain['id']}/export.json")).text)["meeting"] is None


# ---------------------------------------------------------------- lifecycle
def counts(h):
    return [h.svc.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in ("meetings", "meeting_attendees", "action_items")]


async def test_deleting_a_job_and_clearing_history_remove_the_rows(h, wav):
    for _ in range(2):
        job = await meeting_job(h, wav)
        await h.client.post(f"/api/jobs/{job['id']}/action-items", json={"text": "x"})
        await h.wait_status(job["id"])
    assert counts(h) == [2, 4, 2]
    assert (await h.client.delete(f"/api/jobs/{job['id']}")).status_code == 204
    assert counts(h) == [1, 2, 1]
    assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
    await asyncio.wait_for(h.svc.history.wait(), 20)
    assert counts(h) == [0, 0, 0]


async def test_writes_reach_the_meetings_topic(h, wav):
    job = await meeting_job(h, wav)
    v = h.svc.changes._versions["meetings"]
    await asyncio.sleep(0.4)
    v = h.svc.changes._versions["meetings"]
    await h.client.post(f"/api/jobs/{job['id']}/action-items", json={"text": "x"})
    await asyncio.sleep(0.4)
    assert h.svc.changes._versions["meetings"] > v
    v = h.svc.changes._versions["meetings"]
    await h.wait_status(job["id"])
    await h.client.delete(f"/api/jobs/{job['id']}")                    # the cascade names no table of its own
    await asyncio.sleep(0.4)
    assert h.svc.changes._versions["meetings"] > v


async def test_writes_refuse_a_cross_site_origin(h, wav):
    job = await meeting_job(h, wav)
    evil = {"Origin": "https://evil.example.com"}
    jid = job["id"]
    for method, url, body in (("PUT", f"/api/jobs/{jid}/meeting", {"title": "x"}), ("DELETE", f"/api/jobs/{jid}/meeting", None),
                              ("POST", f"/api/jobs/{jid}/meeting/attendees", {"name": "x"}),
                              ("POST", f"/api/jobs/{jid}/action-items", {"text": "x"}),
                              ("POST", f"/api/jobs/{jid}/action-items/extract", {"from": "document"}),
                              ("PATCH", "/api/action-items/x", {"text": "x"}), ("DELETE", "/api/action-items/x", None)):
        r = await h.client.request(method, url, json=body, headers=evil)
        assert r.status_code == 403, (method, url)
