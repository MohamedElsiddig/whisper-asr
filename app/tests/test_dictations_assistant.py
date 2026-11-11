"""P8.1 item 4: the assistant in the dictation history — mode `assistant`, `answer_text`, `steps.assistant` (with the
server-built `understood` line), links, `delivered: answered`, the client's report outcome, derived status, search, the
mode filter, Ask again, what the other re-runs do to an assistant entry. Fakes only; no real keys."""
import logging

import httpx
import pytest

from test_assistant_api import FakeModel, GOOD, NOW, job, model, provider, stub_docs
from test_dictations import ID, ID2, get_entry, say as upload, tag
from whisper_app.dictations import parse_take
from whisper_app.text_models import TextModelService

ASK = {"X-Dictation-Mode": "assistant", "X-Dictation-Client": "mac/0.2.0"}


@pytest.fixture
async def a(h):
    h.svc.assistant.now = lambda: NOW
    return h


async def take(h, wav, i=ID):
    r = await upload(h, wav, headers=tag(i, **ASK))
    assert r.status_code == 200, r.text
    return await get_entry(h, i)


async def ask(h, text, i=ID, **more):
    return await h.client.post("/v1/assistant", json={"text": text, **more}, headers=tag(i))


async def report(h, i=ID, **body):
    return await h.client.post(f"/v1/dictations/{i}/report", json=body)


# ------------------------------------------------------------------ capture
async def test_an_assistant_take_is_an_entry_named_after_the_assistant(a, wav):
    e = await take(a, wav)
    assert e["mode"] == "assistant" and e["client"] == "mac" and e["status"] == "partial" and e["links"] == []
    assert e["text"]["command"] == e["text"]["spoken"] == "مرحبا access to GoDaddy" and e["text"]["answer"] is None
    assert e["text"]["copy"] == e["text"]["command"] and e["text"]["translated"] is None
    [j] = (await a.client.get("/api/jobs?limit=10")).json()["items"]
    assert j["source"] == "dictation" and j["filename"].startswith("Assistant · Mac · ")


async def test_assistant_mode_is_ignored_on_the_translations_route(a, wav):
    r = await upload(a, wav, route="translations", headers=tag(**ASK))
    if r.status_code == 200:
        assert (await get_entry(a))["mode"] == "translate"


async def test_a_dictate_entry_has_no_assistant_fields(a, wav):
    await upload(a, wav, headers=tag())
    e = await get_entry(a)
    assert "command" not in e["text"] and "answer" not in e["text"] and "links" not in e


def test_the_mode_header_accepts_assistant():
    assert parse_take({"x-dictation-id": ID, "x-dictation-mode": "assistant"}, translations=False).mode == "assistant"
    assert parse_take({"x-dictation-id": ID, "x-dictation-mode": "assistant"}, translations=True).mode == "translate"


# ------------------------------------------------------------------ what /v1/assistant stores
async def test_the_answer_the_steps_and_the_links_are_stored(a, wav, monkeypatch):
    jid = job(a)
    await take(a, wav)
    await model(a, monkeypatch)
    body = (await ask(a, "summarise my last recording")).json()
    e = await get_entry(a)
    step = e["steps"]["assistant"]
    assert step["status"] == "ok" and e["status"] == "ok"
    assert step["intent"] == "summarise" and step["source"] == "pattern" and step["target_job_id"] == jid
    assert step["args_public"] == {"target": "last", "length": "short"}
    assert step["understood"] == body["understood"] == "Summarise “Weekly sync” (10 Nov, 10 min)"
    assert step["model"] == "sample-7b-instruct" and step["engine"] == "local" and step["cloud"] is False
    assert e["text"]["answer"] == GOOD and e["text"]["copy"] == GOOD and e["text"]["command"] == "مرحبا access to GoDaddy"
    assert e["links"] == [{"path": f"/#/job/{jid}", "label": "Open recording"}]
    assert "sec" in step and "at" in step


async def test_public_args_never_carry_the_spoken_name_or_question(a, wav, monkeypatch):
    job(a, "Secret project.m4a")
    await take(a, wav)
    await ask(a, "open the secret project")
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["args_public"] == {"target": "named", "what": "recording"} and "secret" not in str(step["args_public"]).lower()
    await model(a, monkeypatch)
    await ask(a, "what did I say about the budget?")
    assert "question" not in (await get_entry(a))["steps"]["assistant"]["args_public"]


async def test_a_cloud_answer_is_marked_on_the_step(a, wav, monkeypatch):
    from test_assistant_api import cloud
    job(a)
    await take(a, wav)
    await cloud(a, monkeypatch)
    await ask(a, "summarise my last recording")
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["cloud"] is True and step["engine"] == "cloud"


@pytest.mark.parametrize("cmd,status,code", [("delete my recordings", "partial", "unsupported"),
                                             ("copy my last transcript", "partial", "no_match")])
async def test_a_refusal_is_a_partial_entry_with_its_code(a, wav, cmd, status, code):
    await take(a, wav)
    assert (await ask(a, cmd)).json()["status"] == "refused"
    e = await get_entry(a)
    assert e["status"] == status and e["steps"]["assistant"]["status"] == "refused" and e["steps"]["assistant"]["code"] == code
    assert e["text"]["answer"] and e["text"]["copy"] == e["text"]["answer"]


async def test_a_failed_answer_is_partial(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    from whisper_app.text_models import TextModelError
    await model(a, monkeypatch, TextModelError(502, "down"))
    await ask(a, "summarise my last recording")
    e = await get_entry(a)
    assert e["status"] == "partial" and e["steps"]["assistant"]["status"] == "failed"
    assert e["steps"]["assistant"]["code"] == "model_failed"


async def test_a_waiting_confirm_is_running_then_a_decline_is_partial(a, wav, monkeypatch):
    job(a, audio_sec=45 * 60)
    await take(a, wav)
    await model(a, monkeypatch)
    body = (await ask(a, "summarise my last recording")).json()
    e = await get_entry(a)
    assert e["status"] == "running" and e["steps"]["assistant"]["status"] == "confirm"
    r = await a.client.post("/v1/assistant/confirm", json={"token": body["confirm"]["token"], "accept": False},
                            headers=tag())
    assert r.json()["status"] == "cancelled"
    e = await get_entry(a)
    assert e["status"] == "partial" and e["steps"]["assistant"]["status"] == "declined"


async def test_a_confirmed_run_ends_ok(a, wav, monkeypatch):
    job(a, audio_sec=45 * 60)
    await take(a, wav)
    await model(a, monkeypatch)
    body = (await ask(a, "summarise my last recording")).json()
    await a.client.post("/v1/assistant/confirm", json={"token": body["confirm"]["token"], "accept": True}, headers=tag())
    e = await get_entry(a)
    assert e["status"] == "ok" and e["steps"]["assistant"]["status"] == "ok" and e["text"]["answer"] == GOOD


async def test_a_stale_wait_is_not_running_forever(a, wav, monkeypatch):
    job(a, audio_sec=45 * 60)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    row = a.svc.dictations.row(ID)
    steps = a.svc.dictations.steps(row)
    steps["assistant"]["at"] = "2026-01-01T00:00:00.000Z"
    a.svc.dictations._write(ID, steps=steps)
    assert (await get_entry(a))["status"] == "partial"


async def test_the_restart_recovery_settles_a_waiting_step(a, wav, monkeypatch):
    job(a, audio_sec=45 * 60)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    assert a.svc.dictations.recover() >= 1
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["status"] == "failed" and step["code"] == "interrupted"


async def test_an_unknown_take_id_stores_nothing_and_history_off_stores_no_answer(a, wav, monkeypatch):
    job(a)
    await model(a, monkeypatch)
    assert (await ask(a, "help", i="aaaaaaaa-0000-4000-8000-000000000000")).status_code == 200
    assert a.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0
    await take(a, wav)
    await a.client.put("/api/settings", json={"dictation_history": False}) if False else a.svc.db.set_setting("dictation_history", False)
    r = await ask(a, "summarise my last recording")
    assert r.json()["status"] == "done"
    assert a.svc.dictations.row(ID)["answer_text"] is None


# ------------------------------------------------------------------ the client's report
async def test_the_report_records_what_the_user_did_with_the_answer(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    r = await report(a, delivered="answered", assistant={"outcome": "copied"})
    assert r.status_code == 200 and r.json()["text"]["delivered"] == "answered"
    await report(a, assistant={"outcome": "opened"})
    await report(a, assistant={"outcome": "spoken"})
    await report(a, assistant={"outcome": "dismissed"})
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["client"] == ["copied", "opened", "spoken", "dismissed"] and step["status"] == "ok"
    await report(a, assistant={"outcome": "copied"})
    assert (await get_entry(a))["steps"]["assistant"]["client"][-1] == "copied"
    assert (await get_entry(a))["steps"]["assistant"]["client"].count("copied") == 1


async def test_a_client_timeout_never_overwrites_a_recorded_answer(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    await report(a, assistant={"outcome": "client-timeout"})
    assert (await get_entry(a))["steps"]["assistant"]["status"] == "ok"


async def test_a_client_timeout_ends_a_waiting_step_and_a_late_answer_keeps_it(a, wav, monkeypatch):
    jid = job(a)
    await take(a, wav)
    fm = await model(a, monkeypatch)
    import asyncio
    fm.gate = asyncio.Event()
    r = await ask(a, "summarise my last recording", wait_sec=0)
    await asyncio.sleep(0.05)
    await report(a, assistant={"outcome": "client-timeout"})
    assert (await get_entry(a))["steps"]["assistant"]["status"] == "client-timeout"
    fm.gate.set()
    await asyncio.sleep(0.1)
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["status"] == "client-timeout" and step["server"]["status"] == "ok"
    assert (await get_entry(a))["text"]["answer"] == GOOD and r.status_code == 202 and jid


@pytest.mark.parametrize("bad", [{"assistant": {"outcome": "pasted"}}, {"assistant": {"status": "copied"}},
                                 {"assistant": {}}, {"assistant": {"outcome": "copied", "x": 1}}, {"delivered": "answered?"}])
async def test_a_bad_report_is_422(a, wav, bad):
    await take(a, wav)
    assert (await report(a, **bad)).status_code == 422


# ------------------------------------------------------------------ list, search, filters
async def test_the_mode_filter_and_the_search_cover_assistant_entries(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    await upload(a, wav, headers=tag(ID2))
    await model(a, monkeypatch, "Gist: the zeppelin budget.\n- agreed")
    await ask(a, "summarise my last recording")
    r = (await a.client.get("/api/dictations?mode=assistant")).json()
    assert [i["id"] for i in r["items"]] == [ID]
    assert [i["id"] for i in (await a.client.get("/api/dictations?q=zeppelin")).json()["items"]] == [ID]
    assert (await a.client.get("/api/dictations?mode=bogus")).status_code == 422


async def test_assistant_entries_are_never_targets_of_the_assistant(a, wav):
    await take(a, wav)
    await ask(a, "help")
    r = await ask(a, "copy the last dictation", i=ID2)
    assert r.json()["status"] == "refused"                    # the only entry is an assistant one


# ------------------------------------------------------------------ Ask again
async def test_ask_again_reruns_the_stored_command_and_stores_the_answer(a, wav, monkeypatch):
    jid = job(a)
    await take(a, wav)
    await model(a, monkeypatch, '{"intent":"none","args":{"reason":"unsupported"}}')
    r = await a.client.post(f"/api/dictations/{ID}/ask", json={})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "refused"        # "مرحبا access to GoDaddy" is not a command
    await model(a, monkeypatch, '{"intent":"open","args":{"what":"recording","target":"last"}}')
    r = await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "open my last recording"})
    assert r.status_code == 200 and r.json()["actions"][0]["path"] == f"/#/job/{jid}"
    e = await get_entry(a)
    assert e["steps"]["assistant"]["status"] == "ok" and e["text"]["command"] == "open my last recording"
    assert e["text"]["answer"] and e["links"][0]["path"] == f"/#/job/{jid}" and e["status"] == "ok"


async def test_ask_again_documents_confirm_through_the_entry(a, wav, monkeypatch):
    jid = job(a)
    p = await provider(a)
    started = stub_docs(a, monkeypatch)
    await take(a, wav)
    body = (await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "make meeting notes for the weekly sync"})).json()
    assert body["status"] == "confirm" and "Claude" in body["confirm"]["prompt"] and started == []
    wrong = await a.client.post(f"/api/dictations/{ID2}/ask/confirm", json={"token": body["confirm"]["token"], "accept": True})
    assert wrong.status_code == 404
    ok = await a.client.post(f"/api/dictations/{ID}/ask/confirm", json={"token": body["confirm"]["token"], "accept": True})
    assert ok.json()["status"] == "done" and started == [(jid, p["id"])]


async def test_ask_again_refusals(a, wav):
    assert (await a.client.post("/api/dictations/nope/ask", json={})).status_code == 404
    await upload(a, wav, headers=tag(ID2))
    r = await a.client.post(f"/api/dictations/{ID2}/ask", json={})
    assert r.status_code == 409 and r.json()["code"] == "mode_unsupported"
    await take(a, wav)
    assert (await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "  "})).json()["code"] == "text_required"
    assert (await a.client.post(f"/api/dictations/{ID}/ask", json={"extra": 1})).status_code == 422
    r = await a.client.post(f"/api/dictations/{ID}/ask", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    await a.client.put("/api/dictation/assistant", json={"enabled": False, "speak_answers": False,
                                                          "confirm_long_min": 30, "documents": "confirm"})
    assert (await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "help"})).json()["code"] == "assistant_off"


# ------------------------------------------------------------------ the other actions on an assistant entry
async def test_cleanup_edit_and_re_clean_are_unsupported_for_an_assistant_entry(a, wav):
    await take(a, wav)
    for path, body in (("cleanup", {}), ("edit", {}), ("retranscribe", {"cleanup": True})):
        r = await a.client.post(f"/api/dictations/{ID}/{path}", json=body)
        assert r.status_code == 409 and r.json()["code"] == "mode_unsupported", path


async def test_re_transcribe_keeps_the_answer(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    r = await a.client.post(f"/api/dictations/{ID}/retranscribe", json={})
    assert r.status_code == 202, r.text
    import asyncio
    for _ in range(200):
        e = await get_entry(a)
        if e["steps"].get("retranscribe", {}).get("status") != "running":
            break
        await asyncio.sleep(0.02)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["text"]["answer"] == GOOD and e["steps"]["assistant"]["status"] == "ok"


async def test_clear_history_removes_assistant_entries_and_summaries(a, wav, monkeypatch):
    job(a)
    await take(a, wav)
    await model(a, monkeypatch)
    await ask(a, "summarise my last recording")
    assert a.svc.db.one("SELECT COUNT(*) AS n FROM assistant_summaries")["n"] == 1
    r = await a.client.post("/api/dictations/clear", json={"confirm": True})
    assert r.status_code == 200 and a.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


# ------------------------------------------------------------------ response_format reaches only the local servers
async def test_a_local_server_that_refuses_response_format_gets_one_retry_without_it(tmp_path):
    from test_text_models import service
    calls = []

    def handler(request):
        if not str(request.url).endswith("/chat/completions"):
            return httpx.Response(404, json={})
        body = __import__("json").loads(request.content)
        calls.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format unsupported"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"intent":"help","args":{}}'},
                                                     "finish_reason": "stop"}]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"model": "m"})
    rf = {"type": "json_schema", "json_schema": {"name": "x", "strict": True, "schema": {"type": "object"}}}
    assert await svc.generate("s", "u", response_format=rf) == '{"intent":"help","args":{}}'
    assert len(calls) == 2 and "response_format" in calls[0] and "response_format" not in calls[1]
    calls.clear()
    assert await svc.generate("s", "u") == '{"intent":"help","args":{}}' and "response_format" not in calls[0]
    db.close()


async def test_a_server_error_that_is_not_a_4xx_is_not_retried_without_the_field(tmp_path):
    from test_text_models import service
    from whisper_app.text_models import TextModelError
    calls = []

    def handler(request):
        if not str(request.url).endswith("/chat/completions"):
            return httpx.Response(404, json={})
        calls.append(1)
        return httpx.Response(500, json={"error": "boom"})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"model": "m"})
    with pytest.raises(TextModelError):
        await svc.generate("s", "u", response_format={"type": "json_schema"})
    assert len(calls) == 1
    db.close()


# ------------------------------------------------------------------ provider, task id, language, live updates, console cancel
async def test_the_step_names_the_provider_the_task_and_the_answer_language(a, wav, monkeypatch):
    from test_assistant_api import GOOD_AR
    job(a)
    await take(a, wav)
    r = await model(a, monkeypatch)
    body = (await ask(a, "summarise my last recording")).json()
    step = (await get_entry(a))["steps"]["assistant"]
    assert (step["provider"], step["engine"], step["cloud"], step["lang"]) == ("LM Studio", "local", False, "en")
    assert step["task_id"] == body["id"] and body["provider"] == "LM Studio"
    r = await model(a, monkeypatch, GOOD_AR)
    a.svc.db.execute("DELETE FROM assistant_summaries")
    await ask(a, "لخّص آخر تسجيل")
    assert (await get_entry(a))["steps"]["assistant"]["lang"] == "ar"


async def test_a_cloud_answer_names_the_providers_own_label(a, wav, monkeypatch):
    from test_assistant_api import cloud
    job(a)
    await take(a, wav)
    await a.client.post("/api/providers", json={"kind": "anthropic", "label": "Claude · Anthropic",
                                                 "api_key": "sk-ant-test-a1b2", "model": "claude-test"})
    await a.client.put("/api/textmodel", json={"source": "cloud", "cloud_allowed": True})
    monkeypatch.setattr(a.svc.text_models, "generate", FakeModel())
    await ask(a, "summarise my last recording")
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["cloud"] is True and step["provider"] == "Claude · Anthropic" and step["model"] == "claude-test"


async def test_a_pattern_answer_has_no_provider_but_still_a_task_id_and_language(a, wav):
    await take(a, wav)
    body = (await ask(a, "help")).json()
    step = (await get_entry(a))["steps"]["assistant"]
    assert "provider" not in step
    assert step["task_id"] == body["id"] and step["lang"] == "en"


async def test_the_running_entry_has_its_task_id_and_the_console_can_stop_it(a, wav, monkeypatch):
    import asyncio
    job(a)
    await take(a, wav)
    fm = await model(a, monkeypatch)
    fm.gate = asyncio.Event()
    r = await ask(a, "summarise my last recording", wait_sec=0)
    await asyncio.sleep(0.05)
    e = await get_entry(a)
    assert e["status"] == "running" and e["steps"]["assistant"]["task_id"] == r.json()["id"]
    c = await a.client.post(f"/v1/assistant/{e['steps']['assistant']['task_id']}/cancel")     # the console: no key
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    e = await get_entry(a)
    assert e["steps"]["assistant"]["status"] == "cancelled" and e["status"] == "partial"


async def test_the_console_password_can_stop_a_task_a_client_key_started(keyed, monkeypatch):
    import asyncio
    h, ca, cb, admin = keyed
    h.svc.assistant.now = lambda: NOW
    job(h)
    fm = await model(h, monkeypatch)
    fm.gate = asyncio.Event()
    body = (await ca.post("/v1/assistant", json={"text": "summarise my last recording", "wait_sec": 0})).json()
    assert (await cb.post(f"/v1/assistant/{body['id']}/cancel")).status_code == 404
    assert (await admin.get(f"/v1/assistant/{body['id']}")).status_code in (200, 202)
    assert (await admin.post(f"/v1/assistant/{body['id']}/cancel")).json()["status"] == "cancelled"


from test_dictations import keyed  # noqa: E402,F401  (fixture)


async def test_the_dictations_topic_hears_every_assistant_state_change(a, wav, monkeypatch):
    import asyncio
    from test_change_feed import Sse
    job(a, audio_sec=45 * 60)
    await take(a, wav)
    await model(a, monkeypatch)
    async with Sse(a.app) as sse:
        n = len(sse.changes("dictations"))
        await asyncio.sleep(0.4)
        body = (await ask(a, "summarise my last recording")).json()            # running -> confirm
        await sse.until(lambda: len(sse.changes("dictations")) > n)
        n = len(sse.changes("dictations"))
        await asyncio.sleep(0.4)
        await a.client.post("/v1/assistant/confirm", json={"token": body["confirm"]["token"], "accept": True},
                            headers=tag())                                      # confirm -> running -> ok
        await sse.until(lambda: len(sse.changes("dictations")) > n)


# ------------------------------------------------------------------ key scoping of dictation targets (QA, P8.1 item 4)
import json as _json
from test_dictations import lan, PASSWORD


@pytest.fixture
async def three(keyed, wav):
    """Key A, key B and the console; B's entry is older, A's newest, each with its own marker text."""
    h, ca, cb, admin = keyed
    h.svc.assistant.now = lambda: NOW
    from test_dictations import say as up
    assert (await up(h, wav, headers=tag(ID2), client=cb)).status_code == 200
    assert (await up(h, wav, headers=tag(ID), client=ca)).status_code == 200
    h.svc.db.execute("UPDATE dictations SET cleaned_text=? WHERE id=?", ("bravo marker only B said", ID2))
    h.svc.db.execute("UPDATE dictations SET cleaned_text=? WHERE id=?", ("alpha marker only A said", ID))
    h.svc.db.execute("UPDATE dictations SET created_at='2026-11-10T10:00:00.000Z' WHERE id=?", (ID2,))
    h.svc.db.execute("UPDATE dictations SET created_at='2026-11-10T11:00:00.000Z' WHERE id=?", (ID,))
    return h, ca, cb, admin


def _copy(body):
    return next(x for x in body["actions"] if x["kind"] == "copy")["text"]


async def test_key_b_copies_only_its_own_last_dictation(three):
    h, ca, cb, admin = three
    b = (await cb.post("/v1/assistant", json={"text": "copy my last dictation"})).json()
    assert b["status"] == "done" and "bravo" in _copy(b) and "alpha" not in _copy(b)
    a = (await ca.post("/v1/assistant", json={"text": "copy my last dictation"})).json()
    assert "alpha" in _copy(a)
    c = (await admin.post("/v1/assistant", json={"text": "copy my last dictation"})).json()
    assert "alpha" in _copy(c)                      # the console sees all: the newest overall


async def test_key_b_open_last_dictation_only_gets_its_own_entry(three):
    h, ca, cb, admin = three
    b = (await cb.post("/v1/assistant", json={"text": "open my last dictation"})).json()
    assert b["status"] == "done" and b["actions"][0]["path"].endswith(f"entry={ID2}")
    assert ID not in _json.dumps(b)
    c = (await admin.post("/v1/assistant", json={"text": "open my last dictation"})).json()
    assert c["actions"][0]["path"].endswith(f"entry={ID}")


async def test_a_key_without_dictations_gets_no_match_not_anothers(keyed, wav, monkeypatch):
    h, ca, cb, admin = keyed
    h.svc.assistant.now = lambda: NOW
    from test_dictations import say as up
    assert (await up(h, wav, headers=tag(ID), client=ca)).status_code == 200
    for text in ("copy my last dictation", "open my last dictation"):
        r = (await cb.post("/v1/assistant", json={"text": text})).json()
        assert r["status"] == "refused" and r["error"]["code"] == "no_match", text
        assert "GoDaddy" not in _json.dumps(r) and ID not in _json.dumps(r)


async def test_translate_my_last_dictation_to_french_sends_only_own_text(three, monkeypatch):
    h, ca, cb, admin = three
    fm = await model(h, monkeypatch, "Bonjour ceci est le marqueur bravo seulement.")
    b = (await cb.post("/v1/assistant", json={"text": "translate my last dictation to French"})).json()
    assert b["status"] in ("done", "failed", "confirm"), b
    sent = " ".join(c["user"] for c in fm.calls)
    assert "alpha marker" not in sent and "only A said" not in sent
    if b["status"] == "done":
        assert "bravo" in sent
    fm.calls.clear()
    a = (await ca.post("/v1/assistant", json={"text": "translate my last dictation to French"})).json()
    sent = " ".join(c["user"] for c in fm.calls)
    assert "bravo" not in sent and "only B said" not in sent


def _router(system, user):
    if "intent" in system and "scope" in system and "JSON" in system:
        return _json.dumps({"intent": "ask", "args": {"question": "what did I say about marker", "scope": "dictations"}})
    return "They said a marker [1]."


async def test_ask_about_dictations_scope_only_returns_own_entries(three, monkeypatch):
    h, ca, cb, admin = three
    fm = await model(h, monkeypatch, _router)
    r = await cb.post("/v1/assistant", json={"text": "marker among my spoken notes, tell me", "wait_sec": 20})
    body = r.json()
    assert body["status"] in ("done", "refused"), body
    blob = _json.dumps(body) + " ".join(c["user"] for c in fm.calls)
    assert "only A said" not in blob and ID not in blob
    assert body["status"] == "done" and body["source"] == "model" and body["intent"] == "ask"
    assert "only B said" in blob                     # its own dictation reached the model as a snippet
    fm.calls.clear()
    r = await admin.post("/v1/assistant", json={"text": "marker among my spoken notes, tell me", "wait_sec": 20})
    blob = _json.dumps(r.json()) + " ".join(c["user"] for c in fm.calls)
    assert "only A said" in blob and "only B said" in blob          # the console reads all
