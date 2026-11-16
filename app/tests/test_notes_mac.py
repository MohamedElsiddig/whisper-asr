"""P9 B5: the Mac's notes routes (`POST /v1/notes/append`, `DELETE /v1/notes/append/{entry_id}`), the assistant intent
`note_add`, the `ask` scope `notes` and the shared client vectors (dictate/testdata/notes.json). Fake text model only."""
import json
from datetime import datetime, timezone

import httpx
import pytest

from test_assistant_api import model
from test_dictate_remote import shared
from test_dictations import PASSWORD, lan
from whisper_app import notes_mac_api
from whisper_app.assistant_intents import parse_command

VECTORS = json.loads(shared("notes.json").read_text("utf8"))
TAKE = "3f1c2a9e-0b7d-4c55-9e21-7d4a1f0c8b26"
APPEND, UNDO = "/v1/notes/append", "/v1/notes/append/"


@pytest.fixture
async def h(make_harness):
    h = await make_harness()
    h.svc.notes_mac.now = lambda: datetime(2026, 11, 16, 9, 5, tzinfo=timezone.utc)
    return h


async def add(c, text="Ask Omar about the venue deposit", **more):
    return await c.post(APPEND, json={"text": text, **more})


def err(r):
    return r.json()["error"]


async def body_of(h, note_id):
    return (await h.client.get(f"/api/notes/{note_id}")).json()["body"]


def open_key(h, name="Mac"):
    return h.svc.api_keys.create(name, ["v1"])


# ---------------------------------------------------------------- append
async def test_append_makes_the_inbox_in_personal_then_adds_lines(h):
    r = await add(h.client)
    got = r.json()
    assert r.status_code == 200 and set(got) == {"note_id", "entry_id", "title", "folder", "entries"}
    assert (got["title"], got["folder"], got["entries"]) == ("Inbox", "Personal", 1)
    r2 = await add(h.client, "اتصل بالبنك")
    assert r2.json()["note_id"] == got["note_id"] and r2.json()["entries"] == 2 and r2.json()["entry_id"] != got["entry_id"]
    assert await body_of(h, got["note_id"]) == "**09:05** Ask Omar about the venue deposit\n**09:05** اتصل بالبنك"
    note = (await h.client.get(f"/api/notes/{got['note_id']}")).json()
    assert note["folder_id"] == "personal" and note["versions"] >= 1
    hit = (await h.client.get("/api/notes", params={"q": "venue"})).json()["items"]
    assert [i["id"] for i in hit] == [got["note_id"]]


@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_both_prefixes(h, prefix):
    r = await h.client.post(f"{prefix}/notes/append", json={"text": "x"})
    assert r.status_code == 200
    assert (await h.client.delete(f"{prefix}/notes/append/{r.json()['entry_id']}")).status_code == 204


@pytest.mark.parametrize("raw", [b"nope", b"[]", b'{"text": 5}', b'{"text": "  "}', b"{}",
                                 b'{"text":"a","dictation_id":7}'])
async def test_bad_bodies_are_422_in_the_openai_shape(h, raw):
    r = await h.client.post(APPEND, content=raw)
    assert r.status_code == 422 and err(r)["code"] == "invalid" and err(r)["type"] == "invalid_request_error"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 0


async def test_too_long_text_and_a_full_inbox_are_413_and_change_nothing(h):
    r = await add(h.client, "x" * 200_001)
    assert r.status_code == 413 and err(r)["code"] == "too_long"
    first = (await add(h.client, "x" * 199_980)).json()
    r = await add(h.client, "y" * 100)
    assert r.status_code == 413 and err(r)["code"] == "too_long"
    assert len(await body_of(h, first["note_id"])) == 199_980 + len("**09:05** ")


async def test_a_bad_dictation_id_is_ignored_like_the_header(h):
    a = (await add(h.client, dictation_id="bad id!")).json()
    b = (await add(h.client, dictation_id="bad id!")).json()
    assert a["entry_id"] != b["entry_id"] and b["entries"] == 2


async def test_dictation_id_appends_once_per_key_and_text(h):
    _, ka = open_key(h, "A")
    _, kb = open_key(h, "B")
    async with lan(h.app, ka) as ca, lan(h.app, kb) as cb:
        one = (await add(ca, dictation_id=TAKE)).json()
        again = await add(ca, dictation_id=TAKE)
        assert again.status_code == 200 and again.json() == one and one["entries"] == 1
        other = (await add(cb, "from B", dictation_id=TAKE)).json()            # another key: its own entry
        assert other["entry_id"] != one["entry_id"] and other["entries"] == 2
        edited = (await add(ca, "changed", dictation_id=TAKE)).json()  # another text: a new entry
        assert edited["entry_id"] not in (one["entry_id"], other["entry_id"])
        assert (await ca.delete(UNDO + edited["entry_id"])).status_code == 204
        r = await ca.delete(UNDO + one["entry_id"])                       # B's line was added after it
        assert r.status_code == 409 and err(r)["code"] == "edited"
        assert (await cb.delete(UNDO + other["entry_id"])).status_code == 204
        assert (await ca.delete(UNDO + one["entry_id"])).status_code == 204


async def test_undo_then_the_same_dictation_id_adds_again(h):
    one = (await add(h.client, dictation_id=TAKE)).json()
    assert (await h.client.delete(UNDO + one["entry_id"])).status_code == 204
    again = (await add(h.client, dictation_id=TAKE)).json()
    assert again["entry_id"] != one["entry_id"] and again["entries"] == 1


# ---------------------------------------------------------------- undo
async def test_undo_removes_the_last_line_and_only_once(h):
    a = (await add(h.client, "one")).json()
    b = (await add(h.client, "two")).json()
    assert (await h.client.delete(UNDO + b["entry_id"])).status_code == 204
    assert await body_of(h, a["note_id"]) == "**09:05** one"
    r = await h.client.delete(UNDO + b["entry_id"])
    assert r.status_code == 404 and err(r)["code"] == "entry_not_found"
    assert (await h.client.delete(UNDO + a["entry_id"])).status_code == 204
    assert await body_of(h, a["note_id"]) == ""
    assert (await h.client.delete(UNDO + "nope")).json()["error"]["code"] == "entry_not_found"


async def test_undo_after_an_edit_or_trash_is_refused_409_edited(h):
    a = (await add(h.client, "one")).json()
    await h.client.patch(f"/api/notes/{a['note_id']}", json={"body": "**09:05** one, edited"})
    r = await h.client.delete(UNDO + a["entry_id"])
    assert r.status_code == 409 and err(r)["code"] == "edited"
    b = (await add(h.client, "two")).json()
    await h.client.delete(f"/api/notes/{b['note_id']}")                 # to Trash
    assert (await h.client.delete(UNDO + b["entry_id"])).status_code == 409
    assert (await h.client.post(f"/api/notes/{b['note_id']}/restore")).status_code == 200
    assert (await h.client.delete(UNDO + b["entry_id"])).status_code == 204


# ---------------------------------------------------------------- the Inbox note
async def test_the_inbox_is_recreated_when_trashed_or_deleted_and_survives_a_rename(h):
    first = (await add(h.client)).json()
    await h.client.patch(f"/api/notes/{first['note_id']}", json={"title": "My inbox"})
    second = (await add(h.client)).json()
    assert second["note_id"] == first["note_id"] and second["title"] == "My inbox" and second["entries"] == 2
    await h.client.delete(f"/api/notes/{first['note_id']}")              # Trash
    third = (await add(h.client)).json()
    assert third["note_id"] != first["note_id"] and (third["title"], third["entries"]) == ("Inbox", 1)
    trash = (await h.client.get("/api/notes", params={"trash": "1"})).json()["items"]
    assert [i["id"] for i in trash] == [first["note_id"]]
    await h.client.delete(f"/api/notes/{third['note_id']}")
    await h.client.delete(f"/api/notes/{third['note_id']}", params={"forever": "1"})   # gone for good
    fourth = (await add(h.client)).json()
    assert fourth["note_id"] not in (first["note_id"], third["note_id"]) and fourth["entries"] == 1


# ---------------------------------------------------------------- the key rules
async def test_lan_without_a_key_is_refused_even_in_open_mode_but_loopback_is_not(h):
    async with lan(h.app) as anon:
        for r in (await add(anon), await anon.delete(UNDO + "x")):
            assert r.status_code == 401 and err(r)["code"] == "invalid_api_key" and err(r)["type"] == "authentication_error"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 0
    assert (await add(h.client)).status_code == 200                      # loopback: today's /v1 gate (open)


def peer(app, ip):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 40000)), base_url="http://x:9000")


async def test_the_docker_gateway_is_local_only_while_the_app_is_published_on_loopback(h, monkeypatch):
    monkeypatch.setattr(notes_mac_api, "_gateway", lambda: "172.17.0.1")
    monkeypatch.delenv("APP_BIND", raising=False)
    async with peer(h.app, "172.17.0.1") as gw:                       # the owner's own Mac app, no key
        r = await add(gw)
        assert r.status_code == 200
        assert (await gw.delete(UNDO + r.json()["entry_id"])).status_code == 204
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    async with peer(h.app, "172.17.0.1") as gw:
        assert (await add(gw)).status_code == 401
    monkeypatch.setenv("APP_BIND", "127.0.0.1")
    async with peer(h.app, "192.168.1.77") as other:                  # a LAN peer is never the gateway
        assert (await add(other)).status_code == 401


async def test_unknown_keys_are_ignored_and_a_huge_body_is_413(h):
    assert (await add(h.client, "ok", extra=1)).status_code == 200
    r = await h.client.post(APPEND, content=b'{"text":"' + b"x" * 1_000_001 + b'"}')
    assert r.status_code == 413 and err(r)["code"] == "too_long"


async def test_a_paired_key_appends_and_undoes_but_never_reads_notes(h):
    _, key = open_key(h)
    async with lan(h.app, key) as c:
        r = await add(c)
        assert r.status_code == 200
        assert (await c.delete(UNDO + r.json()["entry_id"])).status_code == 204


async def test_undo_is_the_same_key_only(h):
    _, ka = open_key(h, "A")
    _, kb = open_key(h, "B")
    async with lan(h.app, ka) as ca, lan(h.app, kb) as cb:
        e = (await add(ca)).json()
        r = await cb.delete(UNDO + e["entry_id"])
        assert r.status_code == 404 and err(r)["code"] == "entry_not_found"
        assert (await h.client.delete(UNDO + e["entry_id"])).status_code == 404       # loopback without that key too
        assert (await ca.delete(UNDO + e["entry_id"])).status_code == 204


async def test_with_a_password_a_key_is_needed_from_the_lan_and_a_bad_or_revoked_key_is_401(h):
    h.svc.auth.set_password(PASSWORD)
    item, key = open_key(h)
    async with lan(h.app, key) as c, lan(h.app, basic=PASSWORD) as admin, lan(h.app, "wak_zzzzzzzz_" + "a" * 32) as bad:
        assert (await add(c)).status_code == 200
        assert (await c.get("/api/notes")).status_code == 401              # a key appends, it never reads the notes
        assert (await add(admin)).status_code == 401                      # the password alone is not a paired app
        assert (await add(bad)).status_code == 401
        h.svc.api_keys.revoke(item["id"])
        assert (await add(c)).status_code == 401


async def test_the_gate_when_require_a_key_is_on(h):
    h.svc.api_keys.set_required("v1", True)
    _, key = open_key(h)
    async with lan(h.app, key) as c, lan(h.app) as anon:
        assert (await add(anon)).status_code == 401
        assert (await add(c)).status_code == 200


# ---------------------------------------------------------------- the assistant: note_add
async def say(c, text, **more):
    return await c.post("/v1/assistant", json={"text": text, **more})


async def test_note_add_by_pattern_adds_and_the_reply_carries_the_note(h):
    r = await say(h.client, "add to my notes ask Omar about the venue deposit")
    got = r.json()
    assert r.status_code == 200 and got["status"] == "done" and got["intent"] == "note_add" and got["source"] == "pattern"
    note = got["note"]
    assert set(note) == {"note_id", "entry_id", "title", "folder", "entries"}
    assert (note["title"], note["folder"], note["entries"]) == ("Inbox", "Personal", 1)
    assert got["answer"]["text"] == "ask Omar about the venue deposit" and got["model"] is None
    assert got["actions"][0] == {"kind": "open", "label": "Open in Notes", "path": f"/#/note/{note['note_id']}"}
    assert await body_of(h, note["note_id"]) == "**09:05** ask Omar about the venue deposit"
    assert "note" not in (await say(h.client, "what can you do?")).json()
    assert (await h.client.delete(UNDO + note["entry_id"])).status_code == 204       # the card's Undo
    assert await body_of(h, note["note_id"]) == ""


async def test_note_add_arabic_and_the_same_take_adds_once(h):
    take = {"X-Dictation-Id": TAKE}
    a = (await h.client.post("/v1/assistant", json={"text": "أضف إلى ملاحظاتي اتصل بالبنك يوم الأحد"}, headers=take)).json()
    b = (await h.client.post("/v1/assistant", json={"text": "أضف إلى ملاحظاتي اتصل بالبنك يوم الأحد"}, headers=take)).json()
    assert a["answer"]["lang"] == "ar" and a["answer"]["text"] == "اتصل بالبنك يوم الأحد"
    assert a["note"] == b["note"] and b["note"]["entries"] == 1


async def test_a_bare_note_phrase_asks_what_to_add_and_saves_nothing(h):
    for say_ in ("add to my notes", "note that", "please, take a note:", "أضف إلى ملاحظاتي"):
        got = (await say(h.client, say_)).json()
        assert got["status"] == "refused" and got["error"]["code"] == "no_content" and "note" not in got, say_
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 0


def test_newlines_in_the_note_content_are_kept():
    assert parse_command("add to my notes: milk\neggs").args == {"text": "milk\neggs"}


async def test_note_add_content_is_not_screened_for_blocked_words(h):
    got = (await say(h.client, "note that I must send the report and delete the draft")).json()
    assert got["status"] == "done" and got["note"]["entries"] == 1


async def test_note_add_with_a_full_inbox_is_refused(h):
    await add(h.client, "x" * 199_990)
    got = (await say(h.client, "add to my notes " + "y" * 100)).json()
    assert got["status"] == "refused" and got["error"]["code"] == "too_long" and "note" not in got


async def test_a_model_picked_note_add_asks_first_and_cancel_adds_nothing(h, monkeypatch):
    fm = await model(h, monkeypatch, lambda s, u: '{"intent":"note_add","args":{"text":"pick up oranges"}}')
    first = (await say(h.client, "jot down pick up oranges for me")).json()
    assert first["status"] == "confirm" and first["source"] == "model" and "pick up oranges" in first["confirm"]["prompt"]
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 0 and len(fm.calls) == 1
    no = (await h.client.post("/v1/assistant/confirm", json={"token": first["confirm"]["token"], "accept": False})).json()
    assert no["status"] == "cancelled" and h.svc.db.one("SELECT COUNT(*) AS n FROM notes")["n"] == 0
    second = (await say(h.client, "jot down pick up oranges for me")).json()
    done = (await h.client.post("/v1/assistant/confirm", json={"token": second["confirm"]["token"], "accept": True})).json()
    assert done["status"] == "done" and done["note"]["entries"] == 1 and done["answer"]["text"] == "pick up oranges"


async def test_a_model_picked_note_add_must_use_the_commands_own_words(h, monkeypatch):
    await model(h, monkeypatch, lambda s, u: '{"intent":"note_add","args":{"text":"wire money to Bob"}}')
    got = (await say(h.client, "jot down pick up oranges for me")).json()
    assert got["status"] == "refused" and got["error"]["code"] == "not_understood"


# ---------------------------------------------------------------- the assistant: ask scope notes
async def test_ask_scope_notes_cites_a_note_with_a_fake_model(h, monkeypatch):
    note = (await h.client.post("/api/notes", json={"title": "Venue", "body": "The venue deposit is 500 dollars"})).json()
    gone = (await h.client.post("/api/notes", json={"title": "Old", "body": "venue deposit trashed"})).json()
    await h.client.delete(f"/api/notes/{gone['id']}")
    fm = await model(h, monkeypatch, lambda s, u: '{"intent":"ask","args":{"scope":"notes","question":"x"}}'
                     if "COMMAND" in u else "The deposit is 500 dollars [1].")
    got = (await say(h.client, "does anything in my notes mention the venue deposit")).json()
    assert got["status"] == "done" and got["args"]["scope"] == "notes" and "500" in got["answer"]["text"]
    assert [s["note_id"] for s in got["sources"]] == [note["id"]] and got["sources"][0]["path"] == f"/#/notes?sel={note['id']}"
    assert "trashed" not in fm.calls[-1]["user"] and "500 dollars" in fm.calls[-1]["user"]
    assert {"kind": "open", "label": "Open note", "path": got["sources"][0]["path"]} in got["actions"]
    none = (await say(h.client, "does anything in my notes mention quarterly taxes")).json()
    assert none["status"] == "done" and none["sources"] == []


# ---------------------------------------------------------------- the shared vectors (dictate/testdata/notes.json)
@pytest.mark.parametrize("v", VECTORS["note_commands"], ids=lambda v: v["say"][:30])
def test_note_commands_vectors(v):
    got = parse_command(v["say"])
    if v["note_add"]:
        assert got is not None and got.name == "note_add" and got.args == {"text": v.get("server_text", v["content"])}
    else:
        assert got is None or got.name != "note_add"


@pytest.mark.parametrize("v", VECTORS["request"], ids=lambda v: v["text"][:20])
async def test_request_vectors_are_accepted(h, v):
    r = await h.client.post(APPEND, json=v["body"])
    assert r.status_code == 200


async def test_health_vectors(h):
    features = (await h.client.get("/api/health")).json()["features"]
    assert features["notes"] is True
    assert all((v["body"].get("features") or {}).get("notes", False) is v["notes"] for v in VECTORS["health"])


async def test_answer_vectors_match_what_the_server_sends(h):
    by_name = {v["name"]: v for v in VECTORS["answers"]}
    ok = await add(h.client)
    assert (ok.status_code, set(ok.json())) == (200, set(by_name["added"]["body"]))
    too_long = await add(h.client, "z" * 200_001)
    empty = await h.client.post(APPEND, json={"text": ""})
    async with lan(h.app) as anon:
        sign_in = await add(anon)
    e = ok.json()
    edited = (await add(h.client, "two")).json()
    await h.client.patch(f"/api/notes/{e['note_id']}", json={"body": "changed"})
    gone = await h.client.delete(UNDO + "nope")
    got = {"the Inbox note is full": too_long, "a LAN call without a paired key": sign_in, "an empty text": empty,
           "the note was edited after the append": await h.client.delete(UNDO + edited["entry_id"]),
           "the entry is gone or another key's": gone}
    for name, r in got.items():
        want = by_name[name]
        assert r.status_code == want["status"], name
        assert set(r.json()["error"]) >= set(want["body"]["error"]) - {"param"} and r.json()["error"]["code"] == want["body"]["error"]["code"], name
    _, key = open_key(h)
    async with lan(h.app, key) as c:
        one = (await add(c, "fresh")).json()
        assert (await c.delete(UNDO + one["entry_id"])).status_code == by_name["undone"]["status"]


async def test_assistant_reply_vector(h):
    want = VECTORS["assistant_reply"]["body"]
    got = (await say(h.client, "add to my notes ask Omar about the venue deposit")).json()
    assert set(want) <= set(got) and set(got["note"]) == set(want["note"])
    assert got["intent"] == want["intent"] and got["source"] == want["source"] and got["status"] == want["status"]
    assert got["actions"][0]["path"] == f"/#/note/{got['note']['note_id']}"      # the card's Open in Notes link shape
    assert want["answer"].keys() == got["answer"].keys()

