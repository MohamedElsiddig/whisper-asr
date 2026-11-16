"""P9 B1: the notes routes (docs/API-CONTRACT.md "P9 — Notes & Collaboration"): folders, notes, Trash, versions,
consent, errors, guards. Jobs, triggers and Clear all are in test_notes.py."""
from datetime import timedelta

import httpx
import pytest

from whisper_app import notes as notes_mod


@pytest.fixture
async def h(make_harness):
    return await make_harness()


def code(r):
    return r.json()["code"]


async def new_note(h, **body):
    r = await h.client.post("/api/notes", json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- folders
async def test_seeded_folders_and_create_rename_unique(h):
    got = (await h.client.get("/api/notes/folders")).json()
    assert [(f["id"], f["system"], f["count"]) for f in got] == [
        ("personal", "personal", 0), ("meetings", "meetings", 0), ("videos", "videos", 0)]
    r = await h.client.post("/api/notes/folders", json={"name": "  Ideas  "})
    assert r.status_code == 201 and r.json()["name"] == "Ideas" and r.json()["system"] is None
    fid = r.json()["id"]
    r = await h.client.post("/api/notes/folders", json={"name": "IDEAS"})        # case-insensitive
    assert r.status_code == 409 and code(r) == "name_taken"
    r = await h.client.patch(f"/api/notes/folders/{fid}", json={"name": "Plans"})
    assert r.json()["name"] == "Plans"
    assert code(await h.client.patch(f"/api/notes/folders/{fid}", json={"name": "Personal"})) == "name_taken"
    r = await h.client.patch("/api/notes/folders/personal", json={"name": "Home"})   # a seeded one can be renamed
    assert r.json()["name"] == "Home" and r.json()["system"] == "personal"


async def test_folder_position_is_an_index_in_the_whole_order(h):
    ids = [(await h.client.post("/api/notes/folders", json={"name": n})).json()["id"] for n in "AB"]
    sys3 = ["personal", "meetings", "videos"]

    async def order():
        return [f["id"] for f in (await h.client.get("/api/notes/folders")).json()]
    assert await order() == sys3 + ids
    await h.client.patch(f"/api/notes/folders/{ids[1]}", json={"position": 0})
    assert await order() == [ids[1]] + sys3 + [ids[0]]
    await h.client.patch("/api/notes/folders/meetings", json={"position": 99})        # past the end = last; system folders move too
    assert await order() == [ids[1], "personal", "videos", ids[0], "meetings"]
    await h.client.patch(f"/api/notes/folders/{ids[0]}", json={"position": 2})
    assert await order() == [ids[1], "personal", ids[0], "videos", "meetings"]
    assert [f["position"] for f in (await h.client.get("/api/notes/folders")).json()] == [0, 1, 2, 3, 4]
    assert code(await h.client.patch(f"/api/notes/folders/{ids[0]}", json={"position": -1})) == "invalid"


@pytest.mark.parametrize("name", ["", "   ", "x" * 61])
async def test_folder_name_validation(h, name):
    r = await h.client.post("/api/notes/folders", json={"name": name})
    assert r.status_code == 422 and code(r) == "invalid_name"


async def test_folder_errors(h):
    assert code(await h.client.post("/api/notes/folders", json={"name": 5})) == "invalid"
    assert code(await h.client.post("/api/notes/folders", content=b"nope")) == "invalid"
    assert code(await h.client.patch("/api/notes/folders/nope", json={"name": "x"})) == "folder_not_found"
    assert code(await h.client.delete("/api/notes/folders/nope")) == "folder_not_found"
    r = await h.client.delete("/api/notes/folders/meetings")
    assert r.status_code == 409 and code(r) == "system_folder"


async def test_folder_delete_needs_move_to_when_not_empty(h):
    fid = (await h.client.post("/api/notes/folders", json={"name": "Work"})).json()["id"]
    n = await new_note(h, title="a", folder_id=fid)
    r = await h.client.delete(f"/api/notes/folders/{fid}")
    assert r.status_code == 409 and code(r) == "folder_not_empty"
    assert code(await h.client.delete(f"/api/notes/folders/{fid}", params={"move_to": "nope"})) == "folder_not_found"
    assert code(await h.client.delete(f"/api/notes/folders/{fid}", params={"move_to": fid})) == "invalid"
    assert (await h.client.delete(f"/api/notes/folders/{fid}", params={"move_to": "personal"})).status_code == 204
    assert (await h.client.get(f"/api/notes/{n['id']}")).json()["folder_id"] == "personal"
    empty = (await h.client.post("/api/notes/folders", json={"name": "Empty"})).json()["id"]
    assert (await h.client.delete(f"/api/notes/folders/{empty}")).status_code == 204


async def test_a_trashed_note_still_blocks_folder_delete(h):
    fid = (await h.client.post("/api/notes/folders", json={"name": "Work"})).json()["id"]
    n = await new_note(h, folder_id=fid)
    await h.client.delete(f"/api/notes/{n['id']}")
    assert code(await h.client.delete(f"/api/notes/folders/{fid}")) == "folder_not_empty"
    folders = (await h.client.get("/api/notes/folders")).json()
    assert next(f for f in folders if f["id"] == fid)["count"] == 0          # count excludes Trash


# ---------------------------------------------------------------- notes CRUD
async def test_create_defaults_and_get(h):
    n = await new_note(h)
    assert n["title"] == "Untitled note" and n["folder_id"] == "personal" and n["origin"] == "manual"
    assert n["body"] == "" and n["jobs"] == [] and n["marks"] == [] and n["total_sec"] is None
    assert n["summary"] == "none" and n["summary_detail"] is None and n["email"] is None and n["versions"] == 0
    assert n["deleted_at"] is None and n["recording_deleted_at"] is None and n["part_deleted_at"] is None
    assert (await h.client.get(f"/api/notes/{n['id']}")).json() == n
    n2 = await new_note(h, title="  Hello  ", body="text", folder_id="meetings")
    assert n2["title"] == "Hello" and n2["folder_id"] == "meetings" and n2["versions"] == 1
    assert n2["preview"] == "text"


async def test_create_errors(h):
    assert code(await h.client.post("/api/notes", json={"folder_id": "nope"})) == "folder_not_found"
    assert code(await h.client.post("/api/notes", json={"job_id": "nope"})) == "job_not_found"
    r = await h.client.post("/api/notes", json={"title": "x" * 201})
    assert r.status_code == 413 and code(r) == "too_long"
    assert (await h.client.post("/api/notes", json={"body": "x" * 200_001})).status_code == 413
    assert code(await h.client.post("/api/notes", json={"title": 3})) == "invalid"
    assert code(await h.client.post("/api/notes", json={"bogus": 1})) == "invalid"
    assert code(await h.client.get("/api/notes/nope")) == "note_not_found"


async def test_reserved_words_are_not_note_ids(h):
    for word in ("trash", "search"):
        r = await h.client.get(f"/api/notes/{word}")
        assert r.status_code == 404 and code(r) == "note_not_found"
    assert (await h.client.get("/api/notes/chats")).status_code == 422             # the chat list (B3) wins; it needs a scope
    assert (await h.client.get("/api/notes/folders")).status_code == 200          # the fixed route wins
    assert (await h.client.post("/api/notes/trash/empty")).json() == {"deleted": 0}


async def test_list_filters_pin_order_and_paging(h):
    a = await new_note(h, title="Alpha budget", body="x")
    b = await new_note(h, title="Beta", body="the budget")
    c = await new_note(h, title="Gamma", folder_id="meetings")
    for n, at in ((a, 1), (b, 2), (c, 3)):                                      # distinct, so ms ties cannot flake
        h.svc.db.execute("UPDATE notes SET updated_at=? WHERE id=?", (f"2026-01-01T00:00:0{at}.000Z", n["id"]))
    await h.client.patch(f"/api/notes/{a['id']}", json={"pinned": True})
    ids = [i["id"] for i in (await h.client.get("/api/notes")).json()["items"]]
    assert ids == [a["id"], c["id"], b["id"]]                                  # pinned first, then updated_at desc
    assert [i["id"] for i in (await h.client.get("/api/notes", params={"pinned": 1})).json()["items"]] == [a["id"]]
    assert [i["id"] for i in (await h.client.get("/api/notes", params={"folder": "meetings"})).json()["items"]] == [c["id"]]
    q = (await h.client.get("/api/notes", params={"q": "budget"})).json()["items"]
    assert {i["id"] for i in q} == {a["id"], b["id"]}
    assert (await h.client.get("/api/notes", params={"q": "%"})).json()["items"] == []        # LIKE is escaped
    assert (await h.client.get("/api/notes", params={"q": "_"})).json()["items"] == []
    lit = await new_note(h, title="100% sure_thing")
    for q in ("100%", "sure_thing", "%", "_"):
        assert [i["id"] for i in (await h.client.get("/api/notes", params={"q": q})).json()["items"]] == [lit["id"]]
    await h.client.delete(f"/api/notes/{lit['id']}", params={"forever": 1})
    seen, cursor = [], None
    for _ in range(3):
        page = (await h.client.get("/api/notes", params={"limit": 1, **({"cursor": cursor} if cursor else {})})).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
    assert seen == ids and cursor is None
    assert code(await h.client.get("/api/notes", params={"limit": 0})) == "invalid"
    assert code(await h.client.get("/api/notes", params={"limit": "x"})) == "invalid"
    assert code(await h.client.get("/api/notes", params={"cursor": "!!"})) == "invalid"


async def test_patch_fields_and_errors(h):
    n = await new_note(h, title="T", body="one")
    nid = n["id"]
    r = await h.client.patch(f"/api/notes/{nid}", json={"title": " New ", "body": "two", "folder_id": "videos", "pinned": True})
    got = r.json()
    assert (got["title"], got["body"], got["folder_id"], got["pinned"]) == ("New", "two", "videos", True)
    assert got["preview"] == "two"
    assert (await h.client.patch(f"/api/notes/{nid}", json={})).json() == got            # nothing changed, nothing bumped
    assert code(await h.client.patch(f"/api/notes/{nid}", json={"title": "  "})) == "invalid"
    assert code(await h.client.patch(f"/api/notes/{nid}", json={"title": None})) == "invalid"
    assert code(await h.client.patch(f"/api/notes/{nid}", json={"pinned": "yes"})) == "invalid"
    assert (await h.client.patch(f"/api/notes/{nid}", json={"title": "x" * 201})).status_code == 413
    assert (await h.client.patch(f"/api/notes/{nid}", json={"body": "x" * 200_001})).status_code == 413
    assert code(await h.client.patch(f"/api/notes/{nid}", json={"folder_id": "nope"})) == "folder_not_found"
    assert code(await h.client.patch("/api/notes/nope", json={"title": "x"})) == "note_not_found"


async def test_edited_elsewhere_carries_their_note(h):
    n = await new_note(h, body="mine")
    ok = await h.client.patch(f"/api/notes/{n['id']}", json={"body": "v2", "base_updated_at": n["updated_at"]})
    assert ok.status_code == 200
    r = await h.client.patch(f"/api/notes/{n['id']}", json={"body": "v3", "base_updated_at": n["updated_at"]})
    assert r.status_code == 409 and code(r) == "edited_elsewhere"
    assert r.json()["note"]["body"] == "v2"
    assert (await h.client.get(f"/api/notes/{n['id']}")).json()["body"] == "v2"            # the stale write changed nothing


# ---------------------------------------------------------------- Trash
async def test_trash_is_read_only_restore_and_delete_forever(h):
    nid = (await new_note(h, title="Keep", body="text"))["id"]
    assert (await h.client.delete(f"/api/notes/{nid}")).status_code == 204
    assert (await h.client.get(f"/api/notes/{nid}")).json()["deleted_at"] is not None       # still readable
    assert (await h.client.get("/api/notes")).json()["items"] == []
    assert [i["id"] for i in (await h.client.get("/api/notes", params={"trash": 1})).json()["items"]] == [nid]
    for r in (await h.client.patch(f"/api/notes/{nid}", json={"title": "x"}),
              await h.client.delete(f"/api/notes/{nid}"),
              await h.client.post(f"/api/notes/{nid}/versions/1/restore")):
        assert r.status_code == 409 and code(r) == "note_in_trash"
    assert (await h.client.get(f"/api/notes/{nid}/versions")).status_code == 200            # reading is allowed
    assert (await h.client.post(f"/api/notes/{nid}/restore")).json()["deleted_at"] is None
    r = await h.client.post(f"/api/notes/{nid}/restore")
    assert r.status_code == 409 and code(r) == "not_in_trash"
    assert (await h.client.patch(f"/api/notes/{nid}", json={"title": "x"})).status_code == 200
    await h.client.delete(f"/api/notes/{nid}")
    assert (await h.client.delete(f"/api/notes/{nid}", params={"forever": 1})).status_code == 204
    assert code(await h.client.get(f"/api/notes/{nid}")) == "note_not_found"
    assert code(await h.client.delete(f"/api/notes/{nid}")) == "note_not_found"
    assert code(await h.client.post(f"/api/notes/{nid}/restore")) == "note_not_found"


async def test_forever_deletes_a_live_note_directly(h):
    nid = (await new_note(h, body="text"))["id"]
    assert (await h.client.delete(f"/api/notes/{nid}", params={"forever": 1})).status_code == 204
    assert code(await h.client.get(f"/api/notes/{nid}")) == "note_not_found"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM note_versions")["n"] == 0                # versions cascade


async def test_empty_trash_and_purge_after_30_days(h):
    a, b, keep = await new_note(h, body="a"), await new_note(h, body="b"), await new_note(h)
    for n in (a, b):
        await h.client.delete(f"/api/notes/{n['id']}")
    assert (await h.client.post("/api/notes/trash/empty")).json() == {"deleted": 2}
    assert (await h.client.get(f"/api/notes/{keep['id']}")).status_code == 200
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes_fts WHERE note_id=?", (a["id"],))["n"] == 0
    old, recent = await new_note(h), await new_note(h)
    h.svc.db.execute("UPDATE notes SET deleted_at='2020-01-01T00:00:00.000Z' WHERE id=?", (old["id"],))
    recent_at = (notes_mod.parse_iso(notes_mod.now_iso()) - timedelta(days=29)).isoformat().replace("+00:00", "Z")
    h.svc.db.execute("UPDATE notes SET deleted_at=? WHERE id=?", (recent_at, recent["id"]))
    h.svc.sweep_now()                                          # the daily retention sweep purges Trash
    assert code(await h.client.get(f"/api/notes/{old['id']}")) == "note_not_found"
    assert (await h.client.get(f"/api/notes/{recent['id']}")).status_code == 200


# ---------------------------------------------------------------- versions
async def test_versions_coalesce_within_two_minutes_and_keep_twenty(h, monkeypatch):
    nid = (await new_note(h, body="v1"))["id"]
    for i in range(2, 5):                                  # typing: all inside 2 minutes = one version
        await h.client.patch(f"/api/notes/{nid}", json={"body": f"v{i}"})
    vs = (await h.client.get(f"/api/notes/{nid}/versions")).json()
    assert len(vs) == 1 and vs[0]["n"] == 1 and vs[0]["chars"] == 2
    clock = {"t": notes_mod.parse_iso(notes_mod.now_iso())}

    def tick():
        clock["t"] += timedelta(minutes=3)
        return clock["t"].isoformat(timespec="milliseconds").replace("+00:00", "Z")
    monkeypatch.setattr(notes_mod, "now_iso", tick)
    for i in range(30):
        assert (await h.client.patch(f"/api/notes/{nid}", json={"body": f"body {i}"})).status_code == 200
    vs = (await h.client.get(f"/api/notes/{nid}/versions")).json()
    assert [v["n"] for v in vs] == list(range(31, 11, -1))                                  # 20, newest first
    assert (await h.client.get(f"/api/notes/{nid}")).json()["versions"] == 20
    r = await h.client.post(f"/api/notes/{nid}/versions/12/restore")                        # n=12 holds "body 10"
    assert r.status_code == 200 and r.json()["body"] == "body 10"
    after = (await h.client.get(f"/api/notes/{nid}/versions")).json()
    assert after[0]["n"] == 32 and len(after) == 20                                         # the restore saved a version
    assert code(await h.client.post(f"/api/notes/{nid}/versions/999/restore")) == "version_not_found"
    assert code(await h.client.get("/api/notes/nope/versions")) == "note_not_found"


async def test_title_change_makes_no_version_and_the_index_follows_the_body(h):
    n = await new_note(h, title="T", body="مُحَمَّد")
    await h.client.patch(f"/api/notes/{n['id']}", json={"title": "T2"})
    assert len((await h.client.get(f"/api/notes/{n['id']}/versions")).json()) == 1
    hit = h.svc.db.one("SELECT 1 FROM notes_fts WHERE notes_fts MATCH ? AND note_id=?", ('"محمد"', n["id"]))
    assert hit is not None                                       # Arabic diacritics are normalised, as segments_fts
    await h.client.patch(f"/api/notes/{n['id']}", json={"body": "other"})
    assert h.svc.db.one("SELECT 1 FROM notes_fts WHERE notes_fts MATCH ?", ('"محمد"',)) is None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes_fts WHERE note_id=?", (n["id"],))["n"] == 1


# ---------------------------------------------------------------- consent
async def test_consent_idempotent_and_reset(h):
    c = (await h.client.get("/api/consent")).json()
    assert c["acknowledged_at"] is None and c["version"] == 1 and set(c["text"]) == {"en", "ar"}
    assert c["text"]["en"].startswith("Recording other people?")
    first = (await h.client.post("/api/consent", json={"acknowledged": True, "client": "mac"})).json()
    assert first["acknowledged_at"]
    again = (await h.client.post("/api/consent", json={"acknowledged": True})).json()
    assert again["acknowledged_at"] == first["acknowledged_at"]                            # the first time is kept
    for bad in ({}, {"acknowledged": False}, {"acknowledged": True, "client": "web"}, {"acknowledged": "yes"}):
        r = await h.client.post("/api/consent", json=bad)
        assert r.status_code == 422 and code(r) == "invalid"
    assert (await h.client.delete("/api/consent")).json()["acknowledged_at"] is None
    assert (await h.client.get("/api/consent")).json()["acknowledged_at"] is None


# ---------------------------------------------------------------- guards
async def test_writes_refuse_a_cross_site_request_and_reads_do_not(h):
    n = await new_note(h)
    nid = n["id"]
    evil = {"Origin": "https://evil.example"}
    for method, path, body in (("POST", "/api/notes", {}), ("PATCH", f"/api/notes/{nid}", {"title": "x"}),
                               ("DELETE", f"/api/notes/{nid}", None), ("POST", f"/api/notes/{nid}/restore", None),
                               ("POST", "/api/notes/folders", {"name": "x"}),
                               ("PATCH", "/api/notes/folders/personal", {"name": "x"}),
                               ("DELETE", "/api/notes/folders/personal", None), ("POST", "/api/notes/trash/empty", None),
                               ("POST", f"/api/notes/{nid}/versions/1/restore", None),
                               ("POST", "/api/consent", {"acknowledged": True}), ("DELETE", "/api/consent", None)):
        r = await h.client.request(method, path, json=body, headers=evil)
        assert r.status_code == 403 and code(r) == "cross_origin", (method, path)
    assert (await h.client.get(f"/api/notes/{nid}", headers=evil)).status_code == 200
    assert (await h.client.get(f"/api/notes/{nid}")).json()["deleted_at"] is None          # nothing was written


async def test_the_access_password_guards_every_route(settings, make_harness):
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password("let-me-in-42")
    lan = httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                            base_url="http://192.168.1.50:9000")
    async with lan:
        for method, path in (("GET", "/api/notes"), ("POST", "/api/notes"), ("GET", "/api/notes/folders"),
                             ("GET", "/api/notes/x"), ("GET", "/api/consent"), ("POST", "/api/notes/trash/empty")):
            assert (await lan.request(method, path)).status_code == 401, path


async def test_health_features_says_notes(h):
    assert (await h.client.get("/api/health")).json()["features"]["notes"] is True


async def test_one_version_in_full_even_from_trash(h):
    nid = (await new_note(h, title="T", body="first text"))["id"]
    v = (await h.client.get(f"/api/notes/{nid}/versions/1")).json()
    assert (v["n"], v["title"], v["body"]) == (1, "T", "first text") and v["created_at"]
    await h.client.delete(f"/api/notes/{nid}")
    assert (await h.client.get(f"/api/notes/{nid}/versions/1")).json()["body"] == "first text"
    assert code(await h.client.get(f"/api/notes/{nid}/versions/9")) == "version_not_found"
    assert code(await h.client.get("/api/notes/nope/versions/1")) == "note_not_found"
