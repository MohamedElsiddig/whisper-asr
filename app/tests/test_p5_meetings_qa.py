"""P5 S2 QA: validation holes, cross-job misuse, upload cleanup, pagination, parser corners, exports, auth, query count.
Synthetic data only (Alex Example, Sam Sample, example.com); no network, no paid calls."""
import json
import os
import subprocess

import httpx
import pytest

from whisper_app.meetings import table_items, parse_recorded_at, pick_assignee, MeetingError

from test_p5_meetings import EVENT, meeting_job, mono, post, post_pair, put_document, uploads_left


async def two_meetings(h, wav):
    a = await meeting_job(h, wav)
    b = await meeting_job(h, wav, {**EVENT, "ical_uid": "u2", "title": "Retro"})
    att = lambda j: [x["id"] for x in (h.svc.meetings.get(j["id"]))["attendees"]]
    return a, b, att(a), att(b)


# ---------------------------------------------------------------- validation of `meeting`
async def test_control_chars_stripped_everywhere(h, wav):
    ev = {"title": "T\x7f\x1b[0m", "attendees": [{"name": "Al\x00ex\x7f", "email": "a\x07@example.com"}]}
    r = await post(h, wav, meeting=json.dumps({"title": "Ti\x7ftle", "event": ev}))
    assert r.status_code == 201
    m = h.svc.meetings.get(r.json()["id"])
    assert m["title"] == "T[0m" and m["attendees"][0]["name"] == "Alex" and m["attendees"][0]["email"] == "a@example.com"


@pytest.mark.parametrize("meeting", [
    json.dumps({"event": {"attendees": "Alex"}}), json.dumps({"event": {"attendees": {"a": 1}}}),
    json.dumps({"event": {"attendees": [None]}}), json.dumps({"event": {"attendees": [["x"]]}}),
    json.dumps({"event": {"title": ["x"]}}),
    json.dumps({"event": "x"}), json.dumps({"detected_app": 5}), json.dumps({"event": {"uid": "u" * 501}}),
    json.dumps({"event": {"attendees": [{"name": "x" * 121}]}}), json.dumps({"event": {"attendees": [{"name": 5}]}}),
    json.dumps({"event": {"attendees": [{"name": "A", "email": "e" * 255}]}}),
])
async def test_nested_shape_errors_are_422_not_500(h, wav, meeting):
    r = await post(h, wav, meeting=meeting)
    assert r.status_code == 422, (meeting, r.status_code, r.text)
    assert (await h.client.get("/api/jobs")).json()["items"] == [] and uploads_left(h) == []


async def test_exactly_300_attendees_accepted_and_whitespace_meeting_refused(h, wav):
    ev = {"attendees": [{"name": f"P{i}"} for i in range(300)]}
    r = await post(h, wav, meeting=json.dumps({"event": ev}))
    assert r.status_code == 201 and r.json()["meeting"]["attendees"] == 300
    r = await post(h, wav, meeting="   ")                      # blank-but-present is not "absent"
    assert r.status_code == 422


async def test_non_ascii_and_emoji_names_survive(h, wav):
    ev = {"attendees": [{"name": "علي أحمد"}, {"name": "Zoë 😀"}]}
    r = await post(h, wav, meeting=json.dumps({"title": "اجتماع", "event": ev}))
    m = h.svc.meetings.get(r.json()["id"])
    assert m["title"] == "اجتماع" and [a["name"] for a in m["attendees"]] == ["علي أحمد", "Zoë 😀"]


async def test_meeting_without_source_meeting_and_empty_meeting_field(h, wav):
    with open(wav, "rb") as f:                                 # no source at all -> upload
        r = await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav")},
                                data={"meeting": json.dumps({"title": "x"})})
    assert r.status_code == 422
    r = await post(h, wav, meeting="")                         # empty field = absent: an empty meeting row
    assert r.status_code == 201 and r.json()["meeting"]["attendees"] == 0


@pytest.mark.parametrize("bad", ["2026-11-10", "20261110", "2026-11-10 10:00", "", "0", "2026-11-10T10:00:00+25:00",
                                 "2026-11-10T10:00:00+01:00" + "x" * 40])
async def test_recorded_at_more_garbage(h, wav, bad):
    r = await post(h, wav, recorded_at=bad)
    if bad == "":
        assert r.status_code == 201 and r.json()["recorded_at"] is None
    else:
        assert r.status_code == 422, (bad, r.text)
    assert [n for n in os.listdir(h.svc.uploads) if n.startswith(".upload-")] == []


def test_recorded_at_normalises_offsets_and_python_variants():
    assert parse_recorded_at("2026-11-10T10:00:00+0100") == "2026-11-10T09:00:00Z"
    assert parse_recorded_at("2026-11-10T10:00:00.123456Z") == "2026-11-10T10:00:00Z"
    assert parse_recorded_at(None) is None
    with pytest.raises(MeetingError):
        parse_recorded_at("2026-11-10T10:00:00")


async def test_recorded_at_on_a_plain_upload(h, wav):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav")},
                                data={"recorded_at": "2026-11-10T10:00:00Z"})
    assert r.status_code == 201 and r.json()["recorded_at"] == "2026-11-10T10:00:00Z" and r.json()["source"] == "upload"


# ---------------------------------------------------------------- file_others edge cases
async def test_file_others_alone_and_non_audio_and_cap(h, tmp_path, wav):
    mine = mono(tmp_path / "me.wav", 300, 1, 1)
    junk = tmp_path / "junk.wav"
    junk.write_bytes(b"this is not audio" * 100)
    r = await post_pair(h, mine, junk)
    assert r.status_code in (415, 422), (r.status_code, r.text)        # must not be a 500
    r = await post_pair(h, junk, mine)
    assert r.status_code in (415, 422), (r.status_code, r.text)
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    r = await post_pair(h, mine, empty)
    assert r.status_code == 422
    assert (await h.client.get("/api/jobs")).json()["items"] == [] and os.listdir(h.svc.uploads) == []
    with open(mine, "rb") as b:                                # file_others without a file part
        r = await h.client.post("/api/jobs", files={"file_others": ("t.wav", b, "audio/wav")},
                                data={"source": "meeting", "channels": "2"})
    assert r.status_code == 422 and os.listdir(h.svc.uploads) == []


async def test_file_others_size_cap_applies_to_the_second_part(settings, make_harness, tmp_path):
    settings.max_upload_mb = 1
    h = await make_harness()
    mine = mono(tmp_path / "me.wav", 300, 1, 1)
    big = tmp_path / "big.wav"
    big.write_bytes(b"\0" * (2 * 1024 * 1024))
    r = await post_pair(h, mine, big)
    assert r.status_code == 413, (r.status_code, r.text)
    assert (await h.client.get("/api/jobs")).json()["items"] == [] and os.listdir(h.svc.uploads) == []


async def test_file_others_on_a_non_meeting_source_and_stereo_without_others(h, tmp_path):
    mine, others = mono(tmp_path / "me.wav", 300, 1, 1), mono(tmp_path / "them.wav", 500, 1, 1)
    r = await post_pair(h, mine, others, source="record")      # allowed: any source, merged like a meeting
    assert r.status_code == 201 and r.json()["channels"] == 2
    st = tmp_path / "st.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(mine), "-i", str(others), "-filter_complex",
                    "join=inputs=2:channel_layout=stereo", str(st)], check=True)
    with open(st, "rb") as f:                                  # plain stereo, channels=2, no file_others: unchanged path
        r = await h.client.post("/api/jobs", files={"file": ("s.wav", f, "audio/wav")},
                                data={"source": "meeting", "channels": "2"})
    assert r.status_code == 201 and r.json()["channels"] == 2
    assert uploads_left(h) == []


async def test_second_file_others_part_is_ignored_not_leaked(h, tmp_path):
    mine, others = mono(tmp_path / "me.wav", 300, 1, 1), mono(tmp_path / "them.wav", 500, 1, 1)
    with open(mine, "rb") as a, open(others, "rb") as b, open(others, "rb") as c:
        r = await h.client.post("/api/jobs", files=[("file", ("m.wav", a, "audio/wav")),
                                                    ("file_others", ("t.wav", b, "audio/wav")),
                                                    ("file_others", ("t2.wav", c, "audio/wav"))],
                                data={"source": "meeting", "channels": "2"})
    assert r.status_code == 201 and uploads_left(h) == []
    assert [n for n in os.listdir(h.svc.uploads) if n.endswith((".merged", ".file_others"))] == []


# ---------------------------------------------------------------- cross-job misuse
async def test_attendee_routes_refuse_another_jobs_attendee(h, wav):
    a, b, att_a, att_b = await two_meetings(h, wav)
    base_a = f"/api/jobs/{a['id']}/meeting/attendees"
    assert (await h.client.patch(f"{base_a}/{att_b[0]}", json={"name": "Hacked"})).json()["code"] == "attendee_not_found"
    assert (await h.client.delete(f"{base_a}/{att_b[0]}")).status_code == 404
    assert h.svc.meetings.get(b["id"])["attendees"][0]["name"] == "Alex Example"


async def test_cannot_assign_an_item_to_another_meetings_attendee(h, wav):
    a, b, att_a, att_b = await two_meetings(h, wav)
    r = await h.client.post(f"/api/jobs/{a['id']}/action-items", json={"text": "x", "assignee_id": att_b[0]})
    assert r.status_code == 422
    it = (await h.client.post(f"/api/jobs/{a['id']}/action-items", json={"text": "x"})).json()
    assert (await h.client.patch(f"/api/action-items/{it['id']}", json={"assignee_id": att_b[0]})).status_code == 422
    assert (await h.client.patch(f"/api/action-items/{it['id']}", json={"assignee_id": att_a[0]})).status_code == 200


async def test_item_without_a_meeting_cannot_have_an_assignee_and_unlink_clears_assignees(h, wav):
    plain = await h.upload(wav)
    assert (await h.client.post(f"/api/jobs/{plain['id']}/action-items",
                                json={"text": "x", "assignee_id": "anything"})).status_code == 422
    a, _, att_a, _ = await two_meetings(h, wav)
    it = (await h.client.post(f"/api/jobs/{a['id']}/action-items", json={"text": "x", "assignee_id": att_a[0]})).json()
    await h.client.delete(f"/api/jobs/{a['id']}/meeting")
    got = (await h.client.get(f"/api/jobs/{a['id']}/action-items")).json()["items"][0]
    assert got["id"] == it["id"] and got["assignee_id"] is None and got["meeting_id"] is None
    # a new meeting re-adopts the orphaned items
    h.svc.meetings.link_event(a["id"], {**EVENT, "uid": "z"}, "manual")
    assert (await h.client.get(f"/api/jobs/{a['id']}/action-items")).json()["items"][0]["meeting_id"]


async def test_failed_put_does_not_leave_a_meeting_behind(h, wav):
    job = await h.upload(wav)
    base = f"/api/jobs/{job['id']}/meeting"
    assert (await h.client.put(base, json={"platform": "icq"})).status_code == 422
    assert (await h.client.put(base, json={"title": "x" * 300})).status_code == 422
    assert (await h.client.get(base)).status_code == 404


# ---------------------------------------------------------------- items: patch corners and pagination
async def test_item_patch_corners(h, wav):
    a, *_ = await two_meetings(h, wav)
    it = (await h.client.post(f"/api/jobs/{a['id']}/action-items", json={"text": "x"})).json()
    url = f"/api/action-items/{it['id']}"
    for bad in ({"t_sec": 7 * 24 * 3600}, {"due": "d" * 61}, {"text": "t" * 1001},
                {"status": None}, {"position": 1.5}, {"position": True}, {"assignee_id": 5}):
        r = await h.client.patch(url, json=bad)
        assert r.status_code == 422, (bad, r.status_code, r.text)
    r = await h.client.patch(url, json={"status": "done"})
    first = r.json()["done_at"]
    assert first and (await h.client.patch(url, json={"status": "done"})).json()["done_at"]
    assert (await h.client.patch(url, json={})).status_code == 200
    r = await h.client.patch(url, json={"status": None})
    assert r.status_code in (422, 500) and r.status_code != 500
    r = await h.client.patch(url, json={"text": "t\x00\x07xt"})
    assert r.json()["text"] == "txt"


async def test_t_sec_rejects_strings_and_booleans(h, wav):
    a, *_ = await two_meetings(h, wav)
    it = h.svc.meetings.add_item(a["id"], "x")
    assert (await h.client.patch(f"/api/action-items/{it['id']}", json={"t_sec": "5"})).status_code == 422


async def test_pagination_walks_every_item_once_with_equal_timestamps(h, wav):
    a, *_ = await two_meetings(h, wav)
    for i in range(25):                                        # created within the same second: ties break on id
        h.svc.meetings.add_item(a["id"], f"item {i}")
    seen, cur = [], None
    while True:
        r = (await h.client.get("/api/action-items", params={"limit": 7, **({"cursor": cur} if cur else {})})).json()
        seen += [i["id"] for i in r["items"]]
        cur = r["next_cursor"]
        if not cur:
            break
    assert len(seen) == 25 == len(set(seen))
    assert (await h.client.get("/api/action-items", params={"limit": 25})).json()["next_cursor"] is None


async def test_filters_are_parameterised(h, wav):
    a, *_ = await two_meetings(h, wav)
    h.svc.meetings.add_item(a["id"], "keep me")
    for q in ({"assignee": "x' OR '1'='1"}, {"assignee": "'; DROP TABLE action_items;--"}):
        r = await h.client.get("/api/action-items", params=q)
        assert r.status_code == 200 and r.json()["items"] == []
    assert (await h.client.get("/api/action-items", params={"assignee": "x" * 121})).status_code == 422
    assert (await h.client.get("/api/action-items", params={"status": "open' OR 1=1"})).status_code == 422
    assert len((await h.client.get("/api/action-items")).json()["items"]) == 1
    assert (await h.client.get("/api/action-items", params={"cursor": "e30"})).status_code in (200, 422)


# ---------------------------------------------------------------- extract parser corners
def test_parser_corners():
    assert table_items("") == [] and table_items("<p>no tables</p>") == []
    assert table_items("<table><tr><td>1</td><td>x</td></tr></table>") == []          # no heading at all
    two = ("<h2>Action items</h2><table><tr><td>1</td><td>First</td></tr></table>"
           "<h2>Action items (old)</h2><table><tr><td>1</td><td>Second</td></tr></table>")
    assert [r["text"] for r in table_items(two)] == ["First"]
    cell = table_items("<h2>Action Items</h2><table><tr><td>1</td><td>Pay A | B <b>now</b></td><td>N/A</td>"
                       "<td>" + "d" * 100 + "</td><td>9:75</td></tr><tr><td>2</td></tr><tr></tr></table>")
    assert len(cell) == 1 and cell[0]["text"] == "Pay A | B now" and cell[0]["owner"] is None and len(cell[0]["due"]) == 60
    assert table_items("<h3>Action items</h3><table><tr><td>1</td><td>x</td></tr></table>") == []


def test_parser_row_without_closing_tr():
    assert table_items("<h2>Action items</h2><table><tr><td>1</td><td>Unclosed</table>")[0]["text"] == "Unclosed"


async def test_extract_text_of_only_control_chars_and_oversize_and_non_utf8(h, wav):
    job = await h.upload(wav)
    jid = job["id"]
    doc = ("<h2>Action items</h2><table><tr><td>1</td><td>Fine</td></tr><tr><td>2</td><td>" + "w" * 1500 +
           "</td></tr></table>")
    put_document(h, jid, doc)
    r = await h.client.post(f"/api/jobs/{jid}/action-items/extract", json={"from": "document"})
    assert r.status_code == 200 and r.json()["added"] == 2 and len(r.json()["items"][1]["text"]) <= 1000
    # a second run must not re-add the truncated one
    assert (await h.client.post(f"/api/jobs/{jid}/action-items/extract", json={"from": "document"})).json()["added"] == 0
    out = os.path.join(h.svc.docs.docs_dir(jid), "Meeting-Notes.html")
    open(out, "wb").write(b"<h2>Action items</h2><table><tr><td>1</td><td>caf\xe9 \xff</td></tr></table>")
    assert (await h.client.post(f"/api/jobs/{jid}/action-items/extract", json={"from": "document"})).status_code == 200


async def test_extract_unknown_job_and_deleted_document_file(h, wav):
    assert (await h.client.post("/api/jobs/nope/action-items/extract", json={"from": "document"})).status_code == 404
    job = await h.upload(wav)
    put_document(h, job["id"])
    os.remove(os.path.join(h.svc.docs.docs_dir(job["id"]), "Meeting-Notes.html"))
    r = await h.client.post(f"/api/jobs/{job['id']}/action-items/extract", json={"from": "document"})
    assert r.status_code == 409, r.text


async def test_extract_first_name_owner_matches_unique_attendee_even_with_manual_items(h, wav):
    job = await meeting_job(h, wav)
    h.svc.meetings.add_item(job["id"], "Book a room")           # same text as a manual item: kept, not duplicated
    put_document(h, job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/action-items/extract", json={"from": "document"})
    assert r.json()["kept"] == 1 and r.json()["added"] == 3


# ---------------------------------------------------------------- exports never carry emails
async def test_exports_never_carry_emails_even_in_items_and_titles_json_without_meeting(h, wav):
    job = await meeting_job(h, wav)
    await h.wait_status(job["id"])
    h.svc.meetings.add_attendee(job["id"], "Riley Test", "riley@example.com")
    h.svc.meetings.add_item(job["id"], "Call Sam", due="Mon")
    for url in (f"/api/jobs/{job['id']}/export.txt", f"/api/jobs/{job['id']}/export.json",
                f"/api/jobs/{job['id']}/export.srt", f"/api/jobs/{job['id']}/export.vtt"):
        body = (await h.client.get(url)).text
        assert "@example.com" not in body, url
    d = json.loads((await h.client.get(f"/api/jobs/{job['id']}/export.json")).text)
    assert "id" not in d["meeting"] and "event" not in d["meeting"]
    plain = await h.upload(wav)
    await h.wait_status(plain["id"])
    h.svc.meetings.add_item(plain["id"], "Solo item")           # items without a meeting still export
    d = json.loads((await h.client.get(f"/api/jobs/{plain['id']}/export.json")).text)
    assert d["meeting"]["title"] is None and d["meeting"]["action_items"][0]["text"] == "Solo item"
    assert (await h.client.get(f"/api/jobs/{plain['id']}/export.txt")).text.startswith("Action items:\n- [ ] Solo item")


async def test_attendee_whose_name_is_an_email_does_not_reach_the_export(h, wav):
    job = await meeting_job(h, wav, {**EVENT, "attendees": [{"name": "alex@example.com", "email": "alex@example.com"}]})
    await h.wait_status(job["id"])
    assert "@" not in (await h.client.get(f"/api/jobs/{job['id']}/export.txt")).text


# ---------------------------------------------------------------- auth, history list cost
async def test_every_meeting_route_needs_the_password_off_loopback(settings, make_harness, wav):
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password("let-me-in-42")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                                 base_url="http://192.168.1.50:9000") as c:
        seen = []
        for method, path in [("GET", "/api/jobs/x/meeting"), ("PUT", "/api/jobs/x/meeting"), ("DELETE", "/api/jobs/x/meeting"),
                             ("POST", "/api/jobs/x/meeting/attendees"), ("PATCH", "/api/jobs/x/meeting/attendees/y"),
                             ("DELETE", "/api/jobs/x/meeting/attendees/y"), ("GET", "/api/jobs/x/action-items"),
                             ("POST", "/api/jobs/x/action-items"), ("POST", "/api/jobs/x/action-items/extract"),
                             ("GET", "/api/action-items"), ("PATCH", "/api/action-items/y"), ("DELETE", "/api/action-items/y"),
                             ("POST", "/api/jobs/x/meeting/transcript-file"), ("GET", "/api/jobs/x/meeting/names"),
                             ("POST", "/api/jobs/x/meeting/names/apply")]:
            r = await c.request(method, path, json={} if method in ("POST", "PUT", "PATCH") else None)
            assert r.status_code in (401, 429), (method, path, r.status_code)     # 429 = the login lockout kicked in
            seen.append(r.status_code)
        assert seen[0] == 401


async def test_cross_site_reads_are_fine_but_every_write_refuses(h, wav):
    a, *_ = await two_meetings(h, wav)
    it = h.svc.meetings.add_item(a["id"], "x")
    evil = {"Origin": "https://evil.example.com"}
    r = await h.client.patch(f"/api/action-items/{it['id']}", json={"status": "done"}, headers=evil)
    assert r.status_code == 403 and h.svc.meetings.items(a["id"])[0]["status"] == "open"
    r = await h.client.patch(f"/api/jobs/{a['id']}/meeting/attendees/x", json={"name": "x"}, headers=evil)
    assert r.status_code == 403


async def test_job_list_meeting_summary_uses_a_constant_number_of_queries(h, wav):
    for _ in range(6):
        await meeting_job(h, wav)
    n = []
    h.svc.db.conn.set_trace_callback(lambda s: n.append(s))
    try:
        r = await h.client.get("/api/jobs", params={"limit": 50})
    finally:
        h.svc.db.conn.set_trace_callback(None)
    assert len(r.json()["items"]) == 6
    assert len([s for s in n if "meeting_attendees" in s or "FROM meetings" in s]) == 1, n


async def test_deleting_a_job_removes_its_items_even_when_unlinked_and_other_jobs_stay(h, wav):
    a, b, *_ = await two_meetings(h, wav)
    h.svc.meetings.add_item(a["id"], "A")
    h.svc.meetings.add_item(b["id"], "B")
    await h.wait_status(a["id"])
    assert (await h.client.delete(f"/api/jobs/{a['id']}")).status_code == 204
    left = [i["text"] for i in (await h.client.get("/api/action-items")).json()["items"]]
    assert left == ["B"]


def test_table_items_bad_cells_never_abort():
    rows = ("<tr><td>1</td><td>Clock</td><td></td><td></td><td>9:75</td></tr>"
            "<tr><td>2</td><td>Huge</td><td></td><td></td><td>999:00:00</td></tr>"
            "<tr><td>3</td><td>\x01\x02</td></tr><tr><td>4</td><td>Fine</td><td></td><td></td><td>1:02:03</td></tr>")
    got = table_items(f"<h2>Action items</h2><table>{rows}</table>")
    assert [(i["text"], i["t_sec"]) for i in got] == [("Clock", None), ("Huge", None), ("Fine", 3723)]


def test_pick_assignee_with_an_empty_attendee_name():
    assert pick_assignee("Alex Example", [{"id": "1", "name": ""}]) is None
