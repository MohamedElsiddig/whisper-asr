"""P8.1 item 4, code-review fixes: a key sees only its own dictations, refuse-before-model stems, Cloud confirm for a
model-picked command, caps, expiry, provider pinning, hierarchical summaries, Ask-again guard, response_format retry.
Fakes only; no real keys."""
import asyncio
import json
import time

import httpx
import pytest

from test_assistant_api import FakeModel, GOOD, NOW, cloud, job, model, provider, say, stub_docs
from test_dictations import ID, ID2, get_entry, keyed, say as upload, tag  # noqa: F401  (fixture)
from whisper_app import assistant as asst
from whisper_app import assistant_intents as ai
from whisper_app import assistant_summary as summ
from whisper_app.assistant_intents import parse_command


@pytest.fixture
async def a(h):
    h.svc.assistant.now = lambda: NOW
    return h


# ---------------------------------------------------------------- C1: a key sees only its own dictations
async def two_dictations(h, wav, ca, cb):
    h.svc.assistant.now = lambda: NOW
    assert (await upload(h, wav, headers=tag(ID), client=ca)).status_code == 200
    assert (await upload(h, wav, headers=tag(ID2), client=cb)).status_code == 200
    h.svc.db.execute("UPDATE segments SET text='alpha dictation of key A godaddy' WHERE job_id=(SELECT job_id FROM dictations WHERE id=?)", (ID,))
    h.svc.db.execute("UPDATE segments SET text='bravo dictation of key B godaddy' WHERE job_id=(SELECT job_id FROM dictations WHERE id=?)", (ID2,))
    h.svc.db.execute("UPDATE dictations SET created_at='2026-11-10T08:00:00.000Z' WHERE id=?", (ID,))
    h.svc.db.execute("UPDATE dictations SET created_at='2026-11-10T09:00:00.000Z' WHERE id=?", (ID2,))     # B is newer


def copy_text(body):
    return next(x for x in body["actions"] if x["kind"] == "copy")["text"]


async def test_copy_last_dictation_is_scoped_to_the_key(keyed, wav):
    h, ca, cb, admin = keyed
    await two_dictations(h, wav, ca, cb)
    assert "alpha" in copy_text((await say(h, "copy the last dictation", client=ca)).json())
    assert "bravo" in copy_text((await say(h, "copy the last dictation", client=cb)).json())
    assert "bravo" in copy_text((await say(h, "copy the last dictation", client=admin)).json())       # the console sees all


async def test_a_key_with_no_dictation_of_its_own_gets_nothing_not_anothers(keyed, wav):
    h, ca, cb, admin = keyed
    h.svc.assistant.now = lambda: NOW
    assert (await upload(h, wav, headers=tag(ID), client=ca)).status_code == 200
    body = (await say(h, "copy the last dictation", client=cb)).json()
    assert body["status"] == "refused" and "alpha" not in json.dumps(body)
    assert (await say(h, "open my last dictation", client=cb)).json()["status"] == "refused"


async def test_translate_last_dictation_is_scoped_to_the_key(keyed, wav, monkeypatch):
    h, ca, cb, admin = keyed
    await two_dictations(h, wav, ca, cb)
    fm = await model(h, monkeypatch, "ترجمة نص الإملاء الخاص بالمفتاح")
    await say(h, "translate my last dictation to Arabic", client=ca)
    assert "alpha" in fm.calls[0]["user"] and "bravo" not in fm.calls[0]["user"]


async def test_open_last_dictation_links_only_the_keys_own_entry(keyed, wav):
    h, ca, cb, admin = keyed
    await two_dictations(h, wav, ca, cb)
    assert (await say(h, "open my last dictation", client=ca)).json()["actions"][0]["path"] == f"/#/dictation?entry={ID}"
    assert (await say(h, "open my last dictation", client=cb)).json()["actions"][0]["path"] == f"/#/dictation?entry={ID2}"


async def test_ask_over_dictations_never_returns_another_keys_text(keyed, wav, monkeypatch):
    h, ca, cb, admin = keyed
    await two_dictations(h, wav, ca, cb)
    fm = await model(h, monkeypatch, lambda s, u: '{"intent":"ask","args":{"scope":"dictations","question":"x"}}'
                     if "COMMAND" in u else "It is in [1].")
    body = (await say(h, "what about godaddy", client=ca)).json()
    assert body["status"] == "done" and body["intent"] == "ask"
    snippets = fm.calls[-1]["user"]
    assert "alpha" in snippets and "bravo" not in snippets
    await say(h, "what about godaddy", client=admin)
    both = fm.calls[-1]["user"]
    assert "alpha" in both and "bravo" in both


async def test_dictations_search_filters_by_key(keyed, wav):
    h, ca, cb, admin = keyed
    await two_dictations(h, wav, ca, cb)
    own, _ = h.svc.dictations.search(q="godaddy", key_id=h.svc.db.one("SELECT api_key_id AS k FROM dictations WHERE id=?", (ID,))["k"])
    assert [i["id"] for i in own] == [ID]
    assert {i["id"] for i in h.svc.dictations.search(q="godaddy")[0]} == {ID, ID2}


# ---------------------------------------------------------------- W2: refusal stems, prefixes, quotes
@pytest.mark.parametrize("say_", [
    "clear all my recordings", "trash the last recording", "export my last recording", "discard my last recording",
    "publish the weekly sync", "move the last recording somewhere", "replace my last recording", "edit my last recording",
    "change my last recording", "update the last recording", "message Ahmed the summary", "call Ahmed",
    "summarise it and send it", "summarise it and sent it", "deleting my recordings", "he emailed it",
    "لخص آخر تسجيل وارسله لأحمد", "وارسلها للجميع", "فاحذف التسجيل", "بادخل", "احذفها", "شارك الملخص",
])
def test_outbound_and_destructive_words_are_refused_with_stems_and_arabic_prefixes(say_):
    got = parse_command(say_)
    assert (got is not None and got.name == "none") or say_ == "بادخل", say_


@pytest.mark.parametrize("say_,name", [
    ("summarise my last call", None), ('summarise the "Delete me" meeting', "Delete me"),
    ("summarise the «Send report» meeting", "Send report"), ("copy my last transcript", None),
])
def test_quoted_names_and_the_word_call_as_a_noun_are_not_refused(say_, name):
    got = parse_command(say_)
    assert got is not None and got.name != "none"
    if name:
        assert got.args["name"] == name


def test_ordinary_arabic_commands_are_not_caught_by_the_prefix_rule():
    assert parse_command("لخص تسجيل الميزانية").name == "summarise"
    assert parse_command("بالعربي لخص آخر تسجيل") is None or parse_command("بالعربي لخص آخر تسجيل").name != "none"


# ---------------------------------------------------------------- W3: Cloud confirm for a model-picked command
async def test_a_model_picked_summary_with_a_cloud_model_asks_first_naming_the_provider(a, monkeypatch):
    job(a)
    fm = await cloud(a, monkeypatch, lambda s, u: '{"intent":"summarise","args":{"target":"last"}}' if "COMMAND" in u else GOOD)
    body = (await say(a, "tell me the tale of my newest capture")).json()
    assert body["status"] == "confirm" and body["source"] == "model" and body["cloud"] is True
    assert "Weekly sync" in body["confirm"]["prompt"] and "sent to Claude (cloud)" in body["confirm"]["prompt"]
    assert len(fm.calls) == 1                                       # only the router (the command) has been sent
    r = (await a.client.post("/v1/assistant/confirm", json={"token": body["confirm"]["token"], "accept": True})).json()
    assert r["status"] == "done" and r["answer"]["text"] == GOOD and len(fm.calls) == 2


async def test_a_model_picked_translation_and_ask_with_cloud_also_confirm(a, monkeypatch):
    job(a)
    await cloud(a, monkeypatch, lambda s, u: '{"intent":"translate_transcript","args":{"target":"last","lang":"fr"}}'
                if "COMMAND" in u else "Nous avons convenu du budget")
    body = (await say(a, "put the newest capture into French")).json()
    assert body["status"] == "confirm" and "sent to" in body["confirm"]["prompt"]


async def test_a_pattern_command_with_cloud_and_a_local_model_route_do_not_confirm(a, monkeypatch):
    job(a)
    await cloud(a, monkeypatch)
    assert (await say(a, "summarise my last recording")).json()["status"] == "done"       # said word for word
    await model(a, monkeypatch, lambda s, u: '{"intent":"summarise","args":{"target":"last"}}' if "COMMAND" in u else GOOD)
    a.svc.db.execute("DELETE FROM assistant_summaries")
    assert (await say(a, "tell me the tale of my newest capture")).json()["status"] == "done"   # a local model: no confirm


# ---------------------------------------------------------------- W4: caps
async def test_the_task_table_is_capped_and_evicts_the_oldest_ended(a, monkeypatch):
    monkeypatch.setattr(asst, "MAX_TASKS", 5)
    first = (await say(a, "help")).json()["id"]
    for _ in range(8):
        assert (await say(a, "help")).status_code == 200
    assert len(a.svc.assistant.tasks) <= 5 and first not in a.svc.assistant.tasks


async def test_running_tasks_at_the_cap_are_429(a, monkeypatch):
    job(a)
    monkeypatch.setattr(asst, "MAX_TASKS", 3)
    fm = await model(a, monkeypatch)
    fm.gate = asyncio.Event()
    for _ in range(3):
        a.svc.db.execute("DELETE FROM assistant_summaries")
        assert (await say(a, "summarise my last recording", wait_sec=0)).status_code == 202
    r = await say(a, "help")
    assert r.status_code == 429 and r.json()["code"] == "busy"
    fm.gate.set()


async def test_confirm_respects_the_running_cap_and_keeps_the_token(a, monkeypatch):
    job(a, audio_sec=45 * 60)
    fm = await model(a, monkeypatch)
    waiting = (await say(a, "summarise my last recording")).json()
    fm.gate = asyncio.Event()
    monkeypatch.setattr(asst, "MAX_RUNNING", 1)
    job(a, "Other.m4a", created="2026-11-10T10:00:00.000Z")
    assert (await say(a, "summarise the other recording", wait_sec=0)).status_code == 202
    r = await a.client.post("/v1/assistant/confirm", json={"token": waiting["confirm"]["token"], "accept": True})
    assert r.status_code == 429 and r.json()["code"] == "busy"
    fm.gate.set()
    await asyncio.sleep(0.1)
    ok = await a.client.post("/v1/assistant/confirm", json={"token": waiting["confirm"]["token"], "accept": True})
    assert ok.status_code == 200 and ok.json()["status"] == "done"


async def test_a_translation_longer_than_the_copy_cap_is_cut(a, monkeypatch):
    job(a)
    monkeypatch.setattr(asst, "MAX_COPY_CHARS", 60)
    await model(a, monkeypatch, "اتفقنا على الميزانية للربع القادم " * 10)
    body = (await say(a, "translate my last transcript to Arabic")).json()
    assert len(body["answer"]["text"]) <= 60 and len(copy_text(body)) <= 60


async def test_a_dictation_longer_than_the_copy_cap_is_not_copied(a, wav, monkeypatch):
    await upload(a, wav, headers=tag())
    monkeypatch.setattr(asst, "MAX_COPY_CHARS", 5)
    body = (await say(a, "copy the last dictation")).json()
    assert not any(x["kind"] == "copy" for x in body["actions"]) and "too long" in body["answer"]["text"]


# ---------------------------------------------------------------- W5: expiry
async def waiting(a, monkeypatch, headers=None):
    job(a, audio_sec=45 * 60)
    await model(a, monkeypatch)
    return (await say(a, "summarise my last recording", headers=headers or {})).json()


async def test_an_expired_confirm_cancels_the_task_and_is_reported_before_reuse(a, monkeypatch):
    body = await waiting(a, monkeypatch)
    tok = body["confirm"]["token"]
    real = time.monotonic
    a.svc.assistant.clock = lambda: real() + 500
    r = await a.client.post("/v1/assistant/confirm", json={"token": tok, "accept": True})
    assert r.status_code == 410 and r.json()["code"] == "expired"
    again = await a.client.post("/v1/assistant/confirm", json={"token": tok, "accept": True})
    assert again.status_code == 410                                    # expiry wins over "used"
    got = (await a.client.get(f"/v1/assistant/{body['id']}")).json()
    assert got["status"] == "cancelled" and got["error"]["code"] == "expired" and got["confirm"] is None


async def test_an_unanswered_card_expires_on_its_own_and_the_entry_says_so(a, wav, monkeypatch):
    await upload(a, wav, headers=tag(**{"X-Dictation-Mode": "assistant"}))
    body = await waiting(a, monkeypatch, headers=tag())
    assert (await get_entry(a))["steps"]["assistant"]["status"] == "confirm"
    real = time.monotonic
    a.svc.assistant.clock = lambda: real() + 500
    got = (await a.client.get(f"/v1/assistant/{body['id']}")).json()
    assert got["status"] == "cancelled"
    step = (await get_entry(a))["steps"]["assistant"]
    assert step["status"] == "cancelled" and step["code"] == "expired"


# ---------------------------------------------------------------- W6: the provider is pinned; Custom is cloud unless local
async def test_documents_refuse_when_the_provider_changed_after_the_question(a, monkeypatch):
    job(a)
    await provider(a, "Claude")
    started = stub_docs(a, monkeypatch)
    body = (await say(a, "generate the documents for my last recording")).json()
    await a.client.post("/api/providers", json={"kind": "anthropic", "label": "Other", "api_key": "sk-ant-test-zz", "model": "m",
                                                 "is_default": True})
    r = (await a.client.post("/v1/assistant/confirm", json={"token": body["confirm"]["token"], "accept": True})).json()
    assert r["status"] == "refused" and "provider changed" in r["answer"]["text"] and started == []


@pytest.mark.parametrize("kind,url,cloud_", [
    ("anthropic", None, True), ("openai", None, True), ("openai_compatible", "https://api.example.invalid/v1", True),
    ("openai_compatible", "http://localhost:1234/v1", False), ("openai_compatible", "http://192.168.1.50:1234/v1", False),
    ("openai_compatible", "http://host.docker.internal:1234/v1", False), ("openai_compatible", "http://gpu-laptop.local:8080/v1", False),
    ("openai_compatible", "http://8.8.8.8/v1", True),
])
def test_a_custom_provider_is_cloud_unless_its_address_is_local(kind, url, cloud_):
    assert asst.is_cloud_provider({"kind": kind, "base_url": url}) is cloud_


async def test_the_documents_confirm_says_cloud_paid_only_for_a_cloud_provider(a, monkeypatch):
    job(a)
    r = await a.client.post("/api/providers", json={"kind": "openai_compatible", "label": "My box", "api_key": "k",
                                                    "base_url": "http://192.168.1.50:1234/v1", "model": "m"})
    assert r.status_code == 201, r.text
    stub_docs(a, monkeypatch)
    prompt = (await say(a, "generate the documents for my last recording")).json()["confirm"]["prompt"]
    assert "My box" in prompt and "paid" not in prompt


# ---------------------------------------------------------------- W7: hierarchical reduce, too long, size-based confirm
def big(n, size=5500):
    return [{"idx": i, "start": i * 60.0, "end": i * 60.0 + 50, "text": f"item {i} " + "word " * (size // 5), "speaker": None}
            for i in range(n)]


def test_calls_for_counts_parts_layers_and_the_final_call():
    assert [summ.calls_for(n) for n in (1, 2, 6, 7, 36, 37)] == [1, 3, 7, 10, 43, 47]


def test_many_parts_are_combined_in_groups_never_all_at_once():
    segs = big(40)
    parts = len(summ.chunk(segs))
    assert parts > summ.GROUP
    sizes, steps = [], []

    async def gen(system, user, max_tokens):
        if "PARTS-" in user:
            sizes.append(user.count("- part"))
            return "- merged" if "this part" in system else "Gist.\n- final"
        return "- part"
    got = asyncio.run(summ.summarise(segs, "en", "short", gen, lambda *a: steps.append(a)))
    assert got.text == "Gist.\n- final" and sizes and max(sizes) <= summ.GROUP
    assert steps[-1][1] + 1 == steps[-1][2] == summ.calls_for(parts)


def test_more_than_max_parts_is_too_long(monkeypatch):
    monkeypatch.setattr(summ, "MAX_PARTS", 2)
    with pytest.raises(summ.TooLong):
        asyncio.run(summ.summarise(big(12), "en", "short", lambda *a: None))


async def test_a_too_long_recording_is_refused_with_an_open_action(a, monkeypatch):
    jid = job(a, segs=big(12), audio_sec=60)
    monkeypatch.setattr(summ, "MAX_PARTS", 2)
    fm = await model(a, monkeypatch)
    body = (await say(a, "summarise my last recording")).json()
    assert body["status"] == "refused" and "too long" in body["answer"]["text"] and body["actions"][0]["path"] == f"/#/job/{jid}"
    assert fm.calls == []


async def test_a_recording_without_a_duration_asks_first_by_transcript_size(a, monkeypatch):
    job(a, segs=[{"start": 0, "end": 5, "text": "x " * 15_000}], audio_sec=None)
    fm = await model(a, monkeypatch)
    body = (await say(a, "summarise my last recording")).json()
    assert body["status"] == "confirm" and fm.calls == []


# ---------------------------------------------------------------- S9, S11
@pytest.mark.parametrize("status,body,retried", [
    (400, {"error": {"message": "nope"}}, True), (404, {"error": "x"}, True), (415, {"error": "x"}, True),
    (422, {"error": "x"}, True),
    (401, {"error": "x"}, False), (403, {"error": "x"}, False), (429, {"error": "slow down"}, False),
    (500, {"error": "x"}, False),
])
async def test_response_format_is_retried_only_when_the_server_refuses_the_field(tmp_path, status, body, retried):
    from test_text_models import service
    from whisper_app.text_models import TextModelError
    calls = []

    def handler(request):
        if not str(request.url).endswith("/chat/completions"):
            return httpx.Response(404, json={})
        sent = json.loads(request.content)
        calls.append("response_format" in sent)
        if "response_format" in sent:
            return httpx.Response(status, json=body)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"model": "m"})
    rf = {"type": "json_schema", "json_schema": {"name": "x", "strict": True, "schema": {"type": "object"}}}
    if retried:
        assert await svc.generate("s", "u", response_format=rf) == "ok" and calls == [True, False]
    else:
        with pytest.raises(TextModelError):
            await svc.generate("s", "u", response_format=rf)
        assert calls == [True]
    db.close()


async def test_ask_again_while_a_task_runs_on_the_entry_is_refused(a, wav, monkeypatch):
    job(a)
    await upload(a, wav, headers=tag(**{"X-Dictation-Mode": "assistant"}))
    fm = await model(a, monkeypatch)
    fm.gate = asyncio.Event()
    r = await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "summarise my last recording"}, params={})
    assert r.status_code in (200, 202) and r.json()["status"] == "running"
    again = await a.client.post(f"/api/dictations/{ID}/ask", json={"text": "help"})
    assert again.status_code == 409 and again.json()["code"] == "running"
    fm.gate.set()
