"""P8.1 item 3: edit by voice in the dictation history — mode `edit`, `selection_text` / `edited_text`, `steps.edit`,
`delivered: edited`, the report, search and the mode filter, Re-run edit, and what the other re-runs do to an edit
entry. Fakes only: a fake worker and a fake `generate()` text model; no real keys, no LM Studio.
"""
import re

import pytest

from test_dictation_cleanup import configure
from test_dictation_edit import FORMAL, SELECTION
from test_dictations import ID, ID2, get_entry, keyed, say, tag  # noqa: F401  (fixture)
from test_dictations_rerun import NEW, settled

EDIT = {"X-Dictation-Mode": "edit", "X-Dictation-Client": "mac/0.2.0"}
SHORTER = "Send me the file by tomorrow, I need it for the meeting."


async def take(h, wav, i=ID):
    r = await say(h, wav, headers=tag(i, **EDIT))
    assert r.status_code == 200, r.text
    return await get_entry(h, i)


async def edit(h, i=ID, **body):
    body.setdefault("text", SELECTION)
    body.setdefault("instruction", "make it formal")
    return await h.client.post("/v1/text/edit", json=body, headers=tag(i))


async def report(h, i=ID, **body):
    return await h.client.post(f"/v1/dictations/{i}/report", json=body)


async def rerun_edit(h, i=ID, **body):
    return await h.client.post(f"/api/dictations/{i}/edit", json=body)


# ------------------------------------------------------------------ capture
async def test_an_edit_take_is_an_entry_with_the_instruction_as_its_job(h, wav):
    e = await take(h, wav)
    assert e["mode"] == "edit" and e["client"] == "mac" and e["status"] == "partial"      # no edit ran yet
    assert e["text"]["spoken"] == "مرحبا access to GoDaddy" and e["text"]["instruction"] == e["text"]["spoken"]
    assert e["text"]["original"] is None and e["text"]["edited"] is None and e["text"]["copy"] is None
    assert e["text"]["translated"] is None and e["text"]["cleaned"] is None
    [job] = (await h.client.get("/api/jobs?limit=10")).json()["items"]
    assert job["source"] == "dictation" and re.match(r"^Edit · Mac · \d\d:\d\d:\d\d$", job["filename"])


async def test_edit_mode_is_never_taken_on_the_translations_route(h, wav):
    r = await say(h, wav, route="translations", headers=tag(**EDIT))
    assert r.status_code in (200, 409)
    if r.status_code == 200:
        assert (await get_entry(h))["mode"] == "translate"


async def test_a_dictate_entry_has_no_edit_fields(h, wav):
    await say(h, wav, headers=tag())
    t = (await get_entry(h))["text"]
    assert "instruction" not in t and "original" not in t and "edited" not in t


# ------------------------------------------------------------------ /v1/text/edit stores
async def test_a_known_id_stores_the_selection_the_result_and_the_step(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    r = await edit(h)
    assert r.json()["edited"] is True and "x-dictation-id" not in r.headers
    e = await get_entry(h)
    assert e["text"]["original"] == SELECTION and e["text"]["edited"] == FORMAL and e["text"]["copy"] == FORMAL
    step = e["steps"]["edit"]
    assert step["status"] == "ok" and (step["op"], step["model"], step["engine"]) == ("formal", "qwen2.5-7b-instruct", "local")
    assert "sec" in step and "reason" not in step and e["status"] == "ok"
    assert e["steps"]["transcribe"]["status"] == "ok"


async def test_the_selection_is_stored_exactly_as_selected(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h, text=f"\n  {SELECTION} \n")
    assert (await get_entry(h))["text"]["original"] == f"\n  {SELECTION} \n"


async def test_a_refused_answer_keeps_the_original_and_marks_the_step(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, "PWNED")
    assert (await edit(h)).json()["edited"] is False
    e = await get_entry(h)
    assert e["text"]["original"] == SELECTION and e["text"]["edited"] is None and e["text"]["copy"] == SELECTION
    assert e["steps"]["edit"]["status"] == "refused" and e["steps"]["edit"]["reason"] == "guard:length"
    assert e["status"] == "partial"


async def test_not_an_edit_is_a_refused_step(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, "CANNOT_EDIT")
    assert (await edit(h, instruction="what time is it")).status_code == 422
    e = await get_entry(h)
    assert e["steps"]["edit"]["status"] == "refused" and e["steps"]["edit"]["code"] == "not_an_edit"
    assert e["text"]["original"] == SELECTION and e["status"] == "partial"


@pytest.mark.parametrize("reply,status,code", [
    (None, "failed", "no_text_model"),
])
async def test_a_failed_call_is_a_failed_step(h, wav, reply, status, code):
    await take(h, wav)
    assert (await edit(h)).status_code == 409
    e = await get_entry(h)
    assert e["steps"]["edit"]["status"] == status and e["steps"]["edit"]["code"] == code
    assert e["steps"]["edit"]["error"] and e["status"] == "partial"


async def test_a_server_timeout_is_a_timeout_step(h, wav, monkeypatch):
    import asyncio
    from whisper_app import dictation_edit as de
    await take(h, wav)
    monkeypatch.setattr(de, "TIMEOUT_MIN_SEC", 0.05)
    await configure(h, monkeypatch)

    async def slow(system, user, max_tokens=None, timeout=None):
        await asyncio.sleep(5)

    monkeypatch.setattr(h.svc.text_models, "generate", slow)
    assert (await edit(h, timeout_sec=0.1)).status_code == 504
    assert (await get_entry(h))["steps"]["edit"]["status"] == "timeout"


async def test_a_bad_request_keeps_the_stored_selection(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    assert (await edit(h, instruction="")).status_code == 422
    e = await get_entry(h)
    assert e["text"]["original"] == SELECTION and e["steps"]["edit"]["status"] == "failed"


async def test_with_history_off_or_an_unknown_id_nothing_is_stored(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    for headers in (tag("unknownunknown"), tag("bad"), {}):
        r = await h.client.post("/v1/text/edit", json={"text": SELECTION, "instruction": "formal"}, headers=headers)
        assert r.status_code == 200 and r.json()["edited"] is True
    e = await get_entry(h)
    assert "edit" not in e["steps"] and e["text"]["original"] is None
    await h.client.put("/api/settings", json={"dictation_history": False})
    r = await edit(h)
    assert r.status_code == 200 and r.json()["text"] == FORMAL                  # the answer is unchanged
    row = h.svc.db.one("SELECT selection_text, edited_text FROM dictations WHERE id=?", (ID,))
    assert row["selection_text"] is None and row["edited_text"] is None


async def test_with_history_off_an_edit_take_leaves_no_entry(h, wav):
    await h.client.put("/api/settings", json={"dictation_history": False})
    r = await say(h, wav, headers=tag(**EDIT))
    assert r.status_code == 200 and "x-dictation-id" not in r.headers
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_a_long_result_is_capped_and_flagged(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, ("word " * 8000).strip())
    assert (await edit(h, instruction="make it longer", text="word " * 3000)).json()["edited"] is True
    e = await get_entry(h)
    assert len(e["text"]["edited"]) == 20000 and e["text"]["truncated"] is True


async def test_an_api_key_only_edits_its_own_entry(keyed, wav, monkeypatch):
    h, ca, cb, admin = keyed
    assert (await say(h, wav, headers=tag(ID, **EDIT), client=ca)).status_code == 200
    await configure(h, monkeypatch, FORMAL)
    body = {"text": SELECTION, "instruction": "make it formal"}
    r = await cb.post("/v1/text/edit", json=body, headers=tag())                    # another key's call
    assert r.status_code == 200 and r.json()["edited"] is True
    assert h.svc.db.one("SELECT selection_text FROM dictations WHERE id=?", (ID,))["selection_text"] is None
    assert (await ca.post("/v1/text/edit", json=body, headers=tag())).status_code == 200
    assert (await admin.get(f"/api/dictations/{ID}")).json()["text"]["edited"] == FORMAL


# ------------------------------------------------------------------ report
async def test_report_delivered_edited_and_the_paste_outcome(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    r = await report(h, delivered="edited", paste={"status": "pasted", "via": "cmd-v"}, total_sec=4.2)
    assert r.status_code == 200
    e = r.json()
    assert e["text"]["delivered"] == "edited" and e["steps"]["paste"]["status"] == "pasted" and e["status"] == "ok"


async def test_a_paste_that_failed_makes_the_edit_partial(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, paste={"status": "failed", "error": "no access"})).json()
    assert e["status"] == "partial"


async def test_report_edit_kept_original(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, delivered="edited", paste={"status": "copied", "via": "clipboard"},
                      edit={"status": "kept-original"})).json()
    assert e["steps"]["edit"]["status"] == "ok" and e["steps"]["edit"]["kept_original"] is True
    assert e["steps"]["edit"]["op"] == "formal" and e["status"] == "ok"


async def test_report_client_timeout_never_overwrites_the_servers_answer(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, edit={"status": "client-timeout"})).json()
    assert e["steps"]["edit"]["status"] == "ok"
    await configure(h, monkeypatch, "PWNED")
    await edit(h)
    assert (await report(h, edit={"status": "client-timeout"})).json()["steps"]["edit"]["status"] == "refused"


async def test_report_client_timeout_when_the_server_never_answered(h, wav):
    await take(h, wav)
    e = (await report(h, edit={"status": "client-timeout"})).json()
    assert e["steps"]["edit"]["status"] == "client-timeout" and e["status"] == "partial"


@pytest.mark.parametrize("body", [{"edit": {"status": "ok"}}, {"edit": {"status": "kept-original", "x": 1}},
                                  {"delivered": "pasted"}, {"edit": "client-timeout"}])
async def test_report_refusals(h, wav, body):
    await take(h, wav)
    r = await report(h, **body)
    assert r.status_code == 422


# ------------------------------------------------------------------ list, search, filter
async def test_the_mode_filter_and_search_cover_edits(h, wav, monkeypatch):
    await say(h, wav, headers=tag(ID2))
    await take(h, wav)
    await configure(h, monkeypatch, "Kindly note: the purple unicorn budget meeting is tomorrow morning at nine.")
    await edit(h, text="the purple unicorn budget meeting is tomorrow morning at nine")
    items = (await h.client.get("/api/dictations?mode=edit")).json()["items"]
    assert [i["id"] for i in items] == [ID] and items[0]["mode"] == "edit"
    assert [i["id"] for i in (await h.client.get("/api/dictations?mode=dictate")).json()["items"]] == [ID2]
    assert (await h.client.get("/api/dictations?mode=nope")).status_code == 422
    # q reaches the original and the result
    for q, hit in (("unicorn", [ID]), ("Kindly note", [ID]), ("never-there", [])):
        got = (await h.client.get("/api/dictations", params={"q": q})).json()["items"]
        assert [i["id"] for i in got] == hit, q


async def test_the_client_list_carries_the_edit_fields(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    [item] = (await h.client.get("/v1/dictations")).json()["items"]
    assert item["mode"] == "edit" and item["text"]["edited"] == FORMAL and item["text"]["original"] == SELECTION


# ------------------------------------------------------------------ Re-run edit
async def test_rerun_edit_replaces_the_result_and_pastes_nothing(h, wav, monkeypatch):
    await take(h, wav)
    calls = await configure(h, monkeypatch, FORMAL)
    await edit(h)
    await report(h, delivered="edited", paste={"status": "pasted", "via": "cmd-v"})
    await configure(h, monkeypatch, SHORTER)
    calls = await configure(h, monkeypatch, SHORTER)
    r = await rerun_edit(h, instruction="make it shorter")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    e = r.json()
    assert e["text"]["edited"] == SHORTER and e["text"]["original"] == SELECTION and e["text"]["copy"] == SHORTER
    assert e["steps"]["edit"]["op"] == "shorter" and e["steps"]["edit"]["instruction"] == "make it shorter"
    assert e["text"]["instruction"] == "make it shorter" and e["text"]["spoken"] == "مرحبا access to GoDaddy"
    assert e["steps"]["paste"]["status"] == "pasted" and e["text"]["delivered"] == "edited"    # nothing new pasted
    assert f"\n{SELECTION}\nTEXT-" in calls[0]["user"] and "<<<TEXT-" in calls[0]["user"]


async def test_rerun_edit_without_a_body_uses_the_stored_instruction(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    spoken = (await get_entry(h))["text"]["spoken"]                 # not a fixed operation: the free prompt
    calls = await configure(h, monkeypatch, "Could you send the file tomorrow, as I need it for the meeting?")
    r = await h.client.post(f"/api/dictations/{ID}/edit")
    assert r.status_code == 200 and r.json()["steps"]["edit"]["op"] == "free"
    assert calls[0]["user"].startswith(f"Instruction: {spoken}\n\n")
    assert r.json()["steps"]["edit"]["instruction"] == spoken


async def test_rerun_edit_a_refused_answer_clears_the_result(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    await configure(h, monkeypatch, "PWNED")
    e = (await rerun_edit(h, instruction="make it formal")).json()
    assert e["text"]["edited"] is None and e["steps"]["edit"]["status"] == "refused"
    assert e["text"]["original"] == SELECTION


async def test_rerun_edit_a_translation_to_another_language(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    await configure(h, monkeypatch, "أرجو أن ترسل لي الملف بحلول الغد، فأنا أحتاجه بشدة للاجتماع")
    e = (await rerun_edit(h, instruction="translate to Arabic")).json()
    assert e["steps"]["edit"]["op"] == "translate" and e["steps"]["edit"]["target"] == "ar"


@pytest.mark.parametrize("reply,status,code", [
    ("CANNOT_EDIT", 422, "not_an_edit"),
    (None, 409, "no_text_model"),
])
async def test_rerun_edit_errors_leave_the_entry_as_it_was(h, wav, monkeypatch, reply, status, code):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    before = await get_entry(h)
    if reply is None:
        await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": ""})
    else:
        await configure(h, monkeypatch, reply)
    r = await rerun_edit(h, instruction="what is the time")
    assert r.status_code == status and r.json()["code"] == code and r.json()["detail"]
    assert (await get_entry(h))["steps"]["edit"] == before["steps"]["edit"]


async def test_rerun_edit_refusals(h, wav, monkeypatch):
    await configure(h, monkeypatch, FORMAL)
    assert (await rerun_edit(h, "0f1e2d3c-nope")).status_code == 404
    await say(h, wav, headers=tag(ID2))                                      # a dictate entry
    r = await rerun_edit(h, ID2)
    assert r.status_code == 409 and r.json()["code"] == "mode_unsupported"
    await take(h, wav)                                                       # an edit entry, no edit ran
    r = await rerun_edit(h)
    assert r.status_code == 409 and r.json()["code"] == "original_gone"
    await edit(h)
    for body in ({"instruction": 5}, {"other": 1}):
        r = await rerun_edit(h, **body)
        assert r.status_code == 422 and r.json()["code"] == "bad_request"
    r = await rerun_edit(h, instruction="y" * 501)
    assert r.status_code == 413 and r.json()["code"] == "instruction_too_long"


async def test_rerun_edit_is_refused_cross_site(h, wav, monkeypatch):
    await take(h, wav)
    r = await h.client.post(f"/api/dictations/{ID}/edit", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "cross_origin"


# ------------------------------------------------------------------ the other actions on an edit entry
async def test_cleanup_on_an_edit_entry_is_mode_unsupported(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch)
    r = await h.client.post(f"/api/dictations/{ID}/cleanup", json={})
    assert r.status_code == 409 and r.json()["code"] == "mode_unsupported"


async def test_retranscribe_re_transcribes_the_instruction_only(h, wav, monkeypatch):
    first = await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    calls = await configure(h, monkeypatch, FORMAL)
    await edit(h)
    h.worker.segments = NEW
    r = await h.client.post(f"/api/dictations/{ID}/retranscribe", json={})
    assert r.status_code == 202
    e = await settled(h)
    assert e["job_id"] != first["job_id"] and e["text"]["spoken"] == "A better transcript of the take"
    assert e["text"]["instruction"] == "make it formal"                      # what the edit used; spoken is the new one
    assert e["text"]["original"] == SELECTION and e["text"]["edited"] == FORMAL and e["steps"]["edit"]["op"] == "formal"
    assert len(calls) == 1                                                  # no automatic re-edit


async def test_retranscribe_with_cleanup_on_an_edit_entry_is_refused(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch)
    r = await h.client.post(f"/api/dictations/{ID}/retranscribe", json={"cleanup": True})
    assert r.status_code == 409 and r.json()["code"] == "mode_unsupported"


async def test_a_client_retry_of_the_instruction_starts_the_edit_over(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    await report(h, delivered="edited")
    r = await say(h, wav, headers=tag(**EDIT))                              # Retry: the same id again
    assert r.status_code == 200
    e = await get_entry(h)
    assert e["attempts"] == 2 and e["text"]["original"] is None and e["text"]["edited"] is None
    assert "edit" not in e["steps"] and e["text"]["delivered"] == "none"


async def test_deleting_an_edit_entry_removes_the_stored_texts(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    assert (await h.client.delete(f"/api/dictations/{ID}")).status_code == 204
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0
    assert (await h.client.get("/api/dictations", params={"q": "tomorrow"})).json()["items"] == []


async def test_the_columns_are_added_to_an_existing_table(make_harness):
    from whisper_app.dictations import Dictations
    h = await make_harness()
    h.svc.db.execute("DROP TABLE dictations")
    h.svc.db.execute("CREATE TABLE dictations (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, client TEXT NOT NULL,"
                     " client_version TEXT, mode TEXT NOT NULL, target TEXT, app_id TEXT, app_name TEXT,"
                     " api_key_id TEXT, translated_text TEXT, cleaned_text TEXT, truncated INTEGER NOT NULL DEFAULT 0,"
                     " delivered TEXT NOT NULL DEFAULT 'none', steps TEXT NOT NULL DEFAULT '{}',"
                     " attempts INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    Dictations(h.svc)
    Dictations(h.svc)                                                       # idempotent
    names = {c["name"] for c in h.svc.db.all("PRAGMA table_info(dictations)")}
    assert {"selection_text", "edited_text", "app_site"} <= names


# ------------------------------------------------------------------ paste.reason and edit.via (web / Mac)
@pytest.mark.parametrize("reason", ["terminal", "moved", "readonly", "access"])
async def test_report_paste_reason_is_stored(h, wav, monkeypatch, reason):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, delivered="edited", paste={"status": "copied", "via": "clipboard", "reason": reason})).json()
    assert e["steps"]["paste"]["reason"] == reason and e["steps"]["paste"]["status"] == "copied"
    assert "reason" not in (await report(h, paste={"status": "pasted", "via": "cmd-v"})).json()["steps"]["paste"]


async def test_report_edit_via_after_the_servers_answer(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, edit={"via": "copy"})).json()
    assert e["steps"]["edit"]["via"] == "copy" and e["steps"]["edit"]["status"] == "ok" and e["status"] == "ok"
    e = (await report(h, edit={"via": "ax", "status": "kept-original"})).json()
    assert e["steps"]["edit"]["via"] == "ax" and e["steps"]["edit"]["kept_original"] is True


async def test_edit_via_primary_is_stored_and_unknown_via_is_ignored(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = (await report(h, edit={"via": "primary"})).json()
    assert e["steps"]["edit"]["via"] == "primary" and e["steps"]["edit"]["status"] == "ok"
    r = await report(h, edit={"via": "clipboard"})                   # unknown: ignored, never a 422
    assert r.status_code == 200 and r.json()["steps"]["edit"]["via"] == "primary"
    r = await report(h, edit={"via": "wat", "status": "kept-original"}, delivered="edited")
    assert r.status_code == 200 and r.json()["steps"]["edit"]["kept_original"] is True
    assert r.json()["steps"]["edit"]["via"] == "primary"


async def test_edit_via_reported_before_the_edit_call_survives_it(h, wav, monkeypatch):
    await take(h, wav)
    e = (await report(h, edit={"via": "ax"})).json()
    assert e["steps"]["edit"]["via"] == "ax" and e["status"] == "partial"
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = await get_entry(h)
    assert e["steps"]["edit"]["via"] == "ax" and e["steps"]["edit"]["status"] == "ok"
    await rerun_edit(h, instruction="make it formal")
    assert (await get_entry(h))["steps"]["edit"]["via"] == "ax"


@pytest.mark.parametrize("body", [{"paste": {"status": "copied", "reason": "other"}},
                                  {"paste": {"status": "copied", "reason": 1}},
                                  {"edit": {"via": 5}}, {"edit": {}}, {"edit": {"via": None}}])
async def test_report_refuses_unknown_reason_and_via(h, wav, body):
    await take(h, wav)
    r = await report(h, **body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"


# ------------------------------------------------------------------ review fixes
async def test_the_instruction_the_call_used_is_stored(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h, instruction="  make   it formal ")
    e = await get_entry(h)
    assert e["steps"]["edit"]["instruction"] == "make it formal" and e["text"]["instruction"] == "make it formal"


async def test_rerun_without_a_body_uses_the_current_transcript(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h, instruction="make it formal")
    h.worker.segments = NEW
    await h.client.post(f"/api/dictations/{ID}/retranscribe", json={})
    await settled(h)
    calls = await configure(h, monkeypatch, "Could you send the file tomorrow, as I need it for the meeting?")
    await h.client.post(f"/api/dictations/{ID}/edit")
    assert calls[0]["user"].startswith("Instruction: A better transcript of the take\n\n")


async def test_a_late_server_answer_never_overwrites_a_client_timeout(h, wav, monkeypatch):
    await take(h, wav)
    await report(h, edit={"status": "client-timeout"})
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    e = await get_entry(h)
    step = e["steps"]["edit"]
    assert step["status"] == "client-timeout" and step["server"]["status"] == "ok" and step["server"]["op"] == "formal"
    assert e["text"]["edited"] == FORMAL and e["status"] == "partial"
    # the console's Re-run edit is deliberate: it replaces the step
    e = (await rerun_edit(h, instruction="make it formal")).json()
    assert e["steps"]["edit"]["status"] == "ok" and "server" not in e["steps"]["edit"]


async def test_kept_original_without_a_recorded_edit_has_no_status(h, wav):
    await take(h, wav)
    e = (await report(h, edit={"status": "kept-original"})).json()
    assert e["steps"]["edit"]["kept_original"] is True and "status" not in e["steps"]["edit"]
    assert e["status"] == "partial"


async def test_a_whitespace_only_selection_is_not_stored(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, FORMAL)
    await edit(h)
    assert (await edit(h, text="  \n ")).status_code == 422
    assert (await get_entry(h))["text"]["original"] == SELECTION


async def test_the_rejected_rewrite_is_stored_on_the_step_but_never_used_as_copy(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, "Kindly send the file tomorrow, thanks a lot for it.")
    assert (await edit(h)).json()["reason"] == "guard:overlap"
    e = await get_entry(h)
    assert e["steps"]["edit"]["rejected_text"] == "Kindly send the file tomorrow, thanks a lot for it."
    assert e["text"]["edited"] is None and e["text"]["copy"] == SELECTION          # the original, never the rewrite
    await configure(h, monkeypatch, FORMAL)
    await rerun_edit(h, instruction="make it formal")
    assert "rejected_text" not in (await get_entry(h))["steps"]["edit"]


async def test_a_stored_rejected_rewrite_is_cut_at_four_thousand(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, "send the file " * 800)                           # 11 200 chars, over the free limit
    await edit(h, instruction="make the second part a question")
    assert len((await get_entry(h))["steps"]["edit"]["rejected_text"]) == 4000
