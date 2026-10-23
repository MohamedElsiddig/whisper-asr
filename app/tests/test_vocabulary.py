"""P3.8 S1: the owner's vocabulary — CRUD, import/export, the prompt budget, the Arabic lead-in both ways,
where the terms are sent (final jobs + Live) and where they are not (/v1, /openai/v1), and the settings switch."""
import json
import sqlite3

import numpy as np
import pytest

from whisper_app.db import Database
from whisper_app.rules import ARABIC_LEAD_IN, prepare_prompt
from whisper_app.vocabulary import BUDGET_CHARS, PREFIX, build_prompt, plan

SR = 16000


# ---------------------------------------------------------------- the prompt builder
def test_prompt_is_user_text_then_terms():
    prompt, used, omitted = build_prompt("Omar and GoDaddy", ["Nawaf Al-Harbi", "نواف"], "en")
    assert prompt == "Omar and GoDaddy Names and terms: Nawaf Al-Harbi, نواف"
    assert prompt.index("Omar") < prompt.index("Names and terms:")
    # chars_used is the term block alone (what the meter shows), not the whole prompt
    assert used == len("Names and terms: Nawaf Al-Harbi, نواف") and omitted == 0


def test_no_terms_keeps_the_old_prompt():
    for language in ("en", "ar", None):
        for user in ("", "Omar", "خالد, GoDaddy"):
            assert build_prompt(user, [], language) == (prepare_prompt(language, user), 0, 0)


def test_budget_is_the_term_block_and_counts_whole_terms():
    block = "Names and terms: Nawaf, Sami"
    terms = ["Nawaf", "Sami", "Al-Harbi"]
    # exactly the block: both fit; the owner's own text is not part of the count
    prompt, used, omitted = build_prompt("Omar", terms[:2], "en", len(block))
    assert prompt == "Omar " + block and used == len(block) and omitted == 0
    # one character short: "Sami" no longer fits, so it and everything after it are dropped
    prompt, used, omitted = build_prompt("Omar", terms, "en", len(block) - 1)
    assert prompt == "Omar Names and terms: Nawaf" and used == len("Names and terms: Nawaf") and omitted == 2
    assert "Al-Harbi" not in prompt


def test_the_user_prompt_is_never_cut():
    """A long custom prompt is sent whole, exactly as /v1 sends it; the terms are reported, not jammed on."""
    user = ("word " * 130).strip()                                  # 649 characters, over the 550 default
    prompt, used, omitted = build_prompt(user, ["Nawaf"], "en")
    assert prompt == user and used == 0 and omitted == 1            # the owner's words win the budget
    assert build_prompt(user, [], "en")[0] == prepare_prompt("en", user)
    # one character under the budget still has room for the term block
    user = "w" * (BUDGET_CHARS - 1)
    assert build_prompt(user, ["Nawaf"], "en")[0] == user + " Names and terms: Nawaf"


def test_a_single_overlong_term_is_dropped_whole():
    term = "A" * 80                                                 # the longest a term may be
    prompt, used, omitted = build_prompt("Omar", [term], "en", 60)
    assert prompt == "Omar" and used == 0 and omitted == 1 and term not in prompt
    # a 20-character budget (the API's minimum) still fits "Names and terms: X"
    assert build_prompt("", ["X"], "en", 20)[0] == "Names and terms: X"


def test_a_later_short_term_never_jumps_the_queue():
    prompt, used, omitted = build_prompt("", ["Nawaf Al-Harbi", "Al"], "en", 25)
    assert prompt == "" and used == 0 and omitted == 2


def test_budget_counts_characters_of_what_is_sent():
    both = len("Names and terms: Nawaf, Sami")
    p = plan("", [{"id": "a", "term": "Nawaf"}, {"id": "b", "term": "Sami"}], "en", both)
    assert p["sent"] == ["a", "b"] and p["omitted"] == [] and p["budget"] == both
    assert p["chars_used"] == len(p["prompt"]) == both
    p = plan("", [{"id": "a", "term": "Nawaf"}, {"id": "b", "term": "Sami"}], "en", both - 1)
    assert p["sent"] == ["a"] and p["omitted"] == ["b"]
    assert p["chars_used"] == len("Names and terms: Nawaf")


def test_arabic_terms_do_not_suppress_the_lead_in_for_a_latin_prompt():
    prompt, _, _ = build_prompt("Omar", ["نواف بن سعد"], "ar")
    assert prompt.startswith(ARABIC_LEAD_IN) and prompt.endswith("Names and terms: نواف بن سعد")
    # ... and an Arabic user prompt still needs no lead-in, whatever the terms are
    prompt, _, _ = build_prompt("خالد, GoDaddy", ["Omar"], "ar")
    assert prompt == "خالد, GoDaddy Names and terms: Omar"
    # unchanged: an empty prompt gets no lead-in (there is nothing to keep Whisper transcribing)
    assert build_prompt("", ["نواف"], "ar")[0] == "Names and terms: نواف"


# ---------------------------------------------------------------- the API (CRUD)
async def test_crud(h):
    r = await h.client.post("/api/vocabulary", json={"term": "  Nawaf   Al-Harbi ", "kind": "person", "lang": "en"})
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["term"] == "Nawaf Al-Harbi" and row["kind"] == "person" and row["lang"] == "en"
    assert row["enabled"] is True and row["source"] == "manual" and row["id"]
    r = await h.client.post("/api/vocabulary", json={"term": "نواف", "lang": "ar"})
    assert r.status_code == 201 and r.json()["kind"] == "term"

    body = (await h.client.get("/api/vocabulary")).json()
    assert [t["term"] for t in body["terms"]] == ["Nawaf Al-Harbi", "نواف"]
    assert body["budget"] == BUDGET_CHARS and body["on"] is True
    assert body["chars_used"] == len("Names and terms: Nawaf Al-Harbi, نواف")
    assert body["omitted"] == 0 and body["not_sent_ids"] == [] and body["chars_max"] == BUDGET_CHARS

    # enabled off: kept, but not sent and not counted
    r = await h.client.patch(f"/api/vocabulary/{row['id']}", json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    body = (await h.client.get("/api/vocabulary")).json()
    assert body["chars_used"] == len("Names and terms: نواف") and len(body["terms"]) == 2

    r = await h.client.patch(f"/api/vocabulary/{row['id']}", json={"enabled": True, "weight": 5})
    assert r.json()["weight"] == 5
    assert (await h.client.get("/api/vocabulary")).json()["terms"][0]["id"] == row["id"]   # weight first

    assert (await h.client.delete(f"/api/vocabulary/{row['id']}")).status_code == 204
    assert (await h.client.delete(f"/api/vocabulary/{row['id']}")).status_code == 404
    assert (await h.client.patch(f"/api/vocabulary/{row['id']}", json={"enabled": True})).status_code == 404
    assert (await h.client.get("/api/vocabulary")).json()["terms"][0]["term"] == "نواف"


async def test_soft_delete_and_undo_keep_the_row(h):
    row = (await h.client.post("/api/vocabulary",
                               json={"term": "Sami", "kind": "person", "note": "the CFO"})).json()
    await h.client.patch(f"/api/vocabulary/{row['id']}", json={"weight": 7})
    r = await h.client.patch(f"/api/vocabulary/{row['id']}", json={"deleted": True})
    assert r.status_code == 204
    body = (await h.client.get("/api/vocabulary")).json()
    assert body["terms"] == [] and body["chars_used"] == 0 and body["not_sent_ids"] == []
    # repeating the soft delete is still fine: the id exists ("404 only for a genuinely missing id")
    assert (await h.client.patch(f"/api/vocabulary/{row['id']}", json={"deleted": True})).status_code == 204
    # a soft-deleted term is not editable, not exported and does not block the same name again
    assert (await h.client.patch(f"/api/vocabulary/{row['id']}", json={"enabled": False})).status_code == 404
    assert (await h.client.get("/api/vocabulary/export?format=txt")).text == ""
    again = (await h.client.post("/api/vocabulary", json={"term": "sami"}))
    assert again.status_code == 201 and again.json()["id"] != row["id"]
    # the term is taken again: restoring the old row would duplicate it
    assert (await h.client.patch(f"/api/vocabulary/{row['id']}", json={"deleted": False})).status_code == 409
    assert (await h.client.delete(f"/api/vocabulary/{again.json()['id']}")).status_code == 204
    # Undo: the same id, note, kind and weight come back in its old place
    r = await h.client.patch(f"/api/vocabulary/{row['id']}", json={"deleted": False})
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["note"], r.json()["kind"], r.json()["weight"]) == \
        (row["id"], "the CFO", "person", 7)
    assert [t["id"] for t in (await h.client.get("/api/vocabulary")).json()["terms"]] == [row["id"]]
    # unknown ids are 404 both ways
    assert (await h.client.patch("/api/vocabulary/nope", json={"deleted": True})).status_code == 404
    assert (await h.client.patch("/api/vocabulary/nope", json={"deleted": False})).status_code == 404


async def test_delete_is_permanent(h):
    vid = (await h.client.post("/api/vocabulary", json={"term": "Sami"})).json()["id"]
    assert (await h.client.delete(f"/api/vocabulary/{vid}")).status_code == 204
    assert (await h.client.delete(f"/api/vocabulary/{vid}")).status_code == 404
    assert (await h.client.patch(f"/api/vocabulary/{vid}", json={"deleted": False})).status_code == 404
    # a soft-deleted row can be deleted for good too
    other = (await h.client.post("/api/vocabulary", json={"term": "Nawaf"})).json()["id"]
    await h.client.patch(f"/api/vocabulary/{other}", json={"deleted": True})
    assert (await h.client.delete(f"/api/vocabulary/{other}")).status_code == 204


async def test_duplicates_and_validation(h):
    assert (await h.client.post("/api/vocabulary", json={"term": "Nawaf"})).status_code == 201
    r = await h.client.post("/api/vocabulary", json={"term": " nawaf "})
    assert r.status_code == 409 and "already in the vocabulary" in r.json()["error"]
    other = (await h.client.post("/api/vocabulary", json={"term": "Sami"})).json()
    r = await h.client.patch(f"/api/vocabulary/{other['id']}", json={"term": "NAWAF"})
    assert r.status_code == 409
    # renaming to itself (other case) is not a duplicate
    assert (await h.client.patch(f"/api/vocabulary/{other['id']}", json={"term": "sami"})).status_code == 200

    for bad in ({"term": ""}, {"term": "   "}, {"term": "x" * 81}, {"term": "Ok", "kind": "nope"},
                {"term": "Ok", "lang": "fr"}, {"term": 5},
                # a comma breaks the prompt list and the txt export→import round trip
                {"term": "Nawaf, Sami"}, {"term": "Ok,person"}):
        assert (await h.client.post("/api/vocabulary", json=bad)).status_code == 422, bad


async def test_dedupe_folds_unicode_case(h):
    """SQLite's lower() is ASCII-only; the term_key is Python casefold() ("Café"/"café" are one term)."""
    assert (await h.client.post("/api/vocabulary", json={"term": "Café"})).status_code == 201
    r = await h.client.post("/api/vocabulary", json={"term": "CAFÉ"})
    assert r.status_code == 409 and "already in the vocabulary" in r.json()["error"]
    out = (await h.client.post("/api/vocabulary/import", json={"text": "café"})).json()
    assert out["added"] == 0 and out["skipped"] == [{"term": "café", "why": "duplicate"}]


async def test_import_and_export(h):
    assert (await h.client.post("/api/vocabulary", json={"term": "Nawaf"})).status_code == 201
    text = "nawaf\nSami,person,ar\nSami\n\nنواف بن سعد\nBad,kind,ar\n" + "x" * 90
    r = await h.client.post("/api/vocabulary/import", json={"text": text})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["added"] == 2 and [t["term"] for t in out["terms"]] == ["Sami", "نواف بن سعد"]
    assert out["skipped_count"] == 4 and out["skipped"][0] == {"term": "nawaf", "why": "duplicate"}
    assert out["terms"][0]["kind"] == "person" and out["terms"][0]["lang"] == "ar"
    assert [s["why"] for s in out["skipped"]][1] == "duplicate"
    assert "kind must be one of" in out["skipped"][2]["why"] and "at most 80" in out["skipped"][3]["why"]
    assert len((await h.client.get("/api/vocabulary")).json()["terms"]) == 3

    txt = await h.client.get("/api/vocabulary/export?format=txt")
    assert txt.text == "Nawaf\nSami\nنواف بن سعد\n" and txt.headers["content-type"].startswith("text/plain")
    assert "vocabulary.txt" in txt.headers["content-disposition"]
    js = await h.client.get("/api/vocabulary/export?format=json")
    assert [t["term"] for t in js.json()] == ["Nawaf", "Sami", "نواف بن سعد"]
    assert set(js.json()[0]) >= {"id", "term", "kind", "lang", "enabled"} and "vocabulary.json" in \
        js.headers["content-disposition"]
    assert (await h.client.get("/api/vocabulary/export?format=csv")).status_code == 422
    assert (await h.client.post("/api/vocabulary/import", json={"text": 5})).status_code == 422


async def test_import_reports_a_row_that_loses_the_unique_race(h, monkeypatch):
    """A term saved between the dedupe read and the write must be reported, never a 500."""
    store = h.svc.vocabulary.store
    real = store.db.execute

    def no_batch(*a, **k):
        raise sqlite3.IntegrityError("UNIQUE constraint failed: vocabulary.term_key")

    calls = {"n": 0}

    def flaky(sql, params=()):
        if sql.startswith("INSERT INTO vocabulary") and calls["n"] == 0:
            calls["n"] += 1
            raise sqlite3.IntegrityError("UNIQUE constraint failed: vocabulary.term_key")
        return real(sql, params)

    monkeypatch.setattr(store.db, "executemany", no_batch)
    monkeypatch.setattr(store.db, "execute", flaky)
    r = await h.client.post("/api/vocabulary/import", json={"text": "One\nTwo"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["added"] == 1 and out["skipped"] == [{"term": "One", "why": "duplicate"}]
    assert [t["term"] for t in out["terms"]] == ["Two"]
    assert len((await h.client.get("/api/vocabulary")).json()["terms"]) == 1


def test_migration_backfills_api_jobs_and_term_keys(tmp_path):
    """A DB from before the P3.8 columns: /v1 jobs must not gain the terms on retry, and old terms get
    the casefold key (the column and its index were not there yet)."""
    path = str(tmp_path / "old.db")
    db = Database(path)
    db.close()
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE jobs DROP COLUMN vocabulary")
    ins = ("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, created_at)"
           " VALUES(?, 'f', ?, 1, 'en', 'done', '2026-10-22T00:00:00Z')")
    con.execute(ins, ("API", "api"))
    con.execute(ins, ("UPLOAD", "upload"))
    con.execute("DROP INDEX IF EXISTS vocabulary_term_key")
    con.execute("ALTER TABLE vocabulary DROP COLUMN term_key")
    con.execute("INSERT INTO vocabulary(id, term, enabled, weight, created_at) VALUES('v1', 'Café', 1, 0, 'x')")
    con.commit()
    con.close()

    db = Database(path)
    assert {r["id"]: r["vocabulary"] for r in db.all("SELECT id, vocabulary FROM jobs")} == \
        {"API": 0, "UPLOAD": 1}
    assert db.one("SELECT term_key FROM vocabulary WHERE id='v1'")["term_key"] == "café"
    # the new unique key is live: the same term in another case cannot be inserted
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO vocabulary(id, term, term_key) VALUES('v2', 'CAFÉ', 'café')")
    db.close()


# ---------------------------------------------------------------- where the terms are sent
async def test_final_job_sends_the_terms_and_records_them(h, wav):
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    await h.client.post("/api/vocabulary", json={"term": "نواف"})
    job = await h.upload(wav, language="en", prompt="Omar")
    job = await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == "Omar Names and terms: Nawaf Al-Harbi, نواف"
    assert job["status"] == "done" and job["vocab_used"] == ["Nawaf Al-Harbi", "نواف"]
    assert h.svc.store.row(job["id"])["vocabulary"] == 1


async def test_a_long_prompt_is_sent_whole_and_the_terms_are_reported(h, wav):
    """The owner's own words are never truncated by the vocabulary budget; past it the terms are dropped."""
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    long_prompt = ("word " * 120).strip()                      # 599 characters, over the 550 budget
    job = await h.upload(wav, language="en", prompt=long_prompt)
    job = await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == long_prompt and job["vocab_used"] == []
    # the meter is still the term block alone (what a job without a custom prompt would send)
    body = (await h.client.get("/api/vocabulary")).json()
    assert body["chars_used"] == len("Names and terms: Nawaf Al-Harbi")
    # /v1 sends the same text, with no terms (decision D5)
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "whisper-1", "prompt": long_prompt, "language": "en"})
    assert r.status_code == 200, r.text
    assert h.worker.calls[-1]["prompt"] == long_prompt


async def test_v1_keeps_its_own_prompt(h, wav):
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "whisper-1", "prompt": "Omar"})
    assert r.status_code == 200, r.text
    assert h.worker.calls[-1]["prompt"] == prepare_prompt("ar", "Omar")     # detected ar, no terms
    assert "Names and terms" not in h.worker.calls[-1]["prompt"]
    items = (await h.client.get("/api/jobs")).json()["items"]
    assert items[0]["vocab_used"] == [] and items[0]["source"] == "api"
    assert h.svc.store.row(items[0]["id"])["vocabulary"] == 0
    # the Groq layout is the same handler
    with open(wav, "rb") as f:
        r = await h.client.post("/openai/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"prompt": "Omar"})
    assert r.status_code == 200 and "Names and terms" not in h.worker.calls[-1]["prompt"]


async def test_setting_off_means_no_injection(h, wav):
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    r = await h.client.put("/api/settings", json={"vocabulary_on": False})
    assert r.status_code == 200 and r.json()["vocabulary_on"] is False
    assert r.json()["vocabulary_budget_chars"] == BUDGET_CHARS
    job = await h.upload(wav, language="en", prompt="Omar")
    job = await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == "Omar" and job["vocab_used"] == []
    body = (await h.client.get("/api/vocabulary")).json()
    assert body["on"] is False and body["chars_used"] == 0 and len(body["terms"]) == 1
    # back on, and a smaller budget is honoured
    r = await h.client.put("/api/settings", json={"vocabulary_on": True, "vocabulary_budget_chars": 30})
    assert r.json()["vocabulary_budget_chars"] == 30
    job = await h.upload(wav, language="en", prompt="Omar")
    job = await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == "Omar"                       # the term does not fit in 30 chars
    assert job["vocab_used"] == []
    assert (await h.client.put("/api/settings", json={"vocabulary_budget_chars": None})).status_code == 422


def pcm(t0, length, level=0.1):
    a = np.full(int(round(length * SR)), level, dtype="<f4")
    a[0] = t0 / 1000
    return a.tobytes()


async def test_live_session_uses_the_terms_snapshotted_at_create(h):
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    r = await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "Omar"})
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    await h.client.post("/api/vocabulary", json={"term": "Late Term"})      # during the session
    r = await h.client.post(f"/api/live/sessions/{sid}/audio?channel=L&t0=0", content=pcm(0, 4),
                            headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    assert h.worker.calls[-1]["prompt"] == "Omar Names and terms: Nawaf Al-Harbi"
    # a new session picks the new term up
    sid2 = (await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "Omar"})).json()[
        "session_id"]
    await h.client.post(f"/api/live/sessions/{sid2}/audio?channel=L&t0=0", content=pcm(0, 4),
                        headers={"Content-Type": "application/octet-stream"})
    assert h.worker.calls[-1]["prompt"] == "Omar Names and terms: Nawaf Al-Harbi, Late Term"
    await h.client.delete(f"/api/live/sessions/{sid}")
    await h.client.delete(f"/api/live/sessions/{sid2}")


async def test_live_arabic_lead_in_survives_arabic_terms(h):
    await h.client.post("/api/vocabulary", json={"term": "نواف", "lang": "ar"})
    sid = (await h.client.post("/api/live/sessions", json={"channels": 1, "language": "ar", "prompt": "Omar"})).json()[
        "session_id"]
    await h.client.post(f"/api/live/sessions/{sid}/audio?channel=L&t0=0", content=pcm(0, 4),
                        headers={"Content-Type": "application/octet-stream"})
    prompt = h.worker.calls[-1]["prompt"]
    assert prompt.startswith(ARABIC_LEAD_IN) and prompt.endswith("Names and terms: نواف")
    await h.client.delete(f"/api/live/sessions/{sid}")


async def test_retry_keeps_the_api_job_flag(h, wav):
    with open(wav, "rb") as f:
        assert (await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                    data={"model": "whisper-1"})).status_code == 200
    jid = (await h.client.get("/api/jobs")).json()["items"][0]["id"]
    r = await h.client.post(f"/api/jobs/{jid}/retry")
    assert r.status_code == 201 and r.json()["vocab_used"] == []
    assert h.svc.store.row(r.json()["id"])["vocabulary"] == 0


async def test_store_rejects_a_non_bool_enabled(h):
    """The store validates too (MCP/import/tests call it directly, not only through Pydantic)."""
    from whisper_app.vocabulary import VocabularyError
    with pytest.raises(VocabularyError) as e:
        h.svc.vocabulary.store.create("Ok", enabled="yes")
    assert e.value.status == 422
    vid = (await h.client.post("/api/vocabulary", json={"term": "Ok"})).json()["id"]
    with pytest.raises(VocabularyError):
        h.svc.vocabulary.store.update(vid, {"weight": True})
    with pytest.raises(VocabularyError):
        h.svc.vocabulary.store.import_text(5)
    assert (await h.client.patch(f"/api/vocabulary/{vid}", json={"weight": "x"})).status_code == 422
