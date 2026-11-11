"""A64: the thinking level per task (clean-up batch). Fakes only: a fake LM Studio (httpx.MockTransport), fake provider
SDK factories — no network, no paid call, never a real key."""
import json
import re
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from test_documents import FakeAnthropic, FakeOpenAI, good_response
from test_text_models import FakeSettings, service, thinking_server
from whisper_app.providers import ProviderClients
from whisper_app.text_models import (HIGH_TOKEN_FACTOR, THINKING_BAD, THINKING_SETTING, THINKING_TASKS,
                                     TextModelError, thinking_task)


def _req(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://x.invalid"))


def _status_error(cls, status):
    return cls("refused", response=_req(status), body=None)


# ---------------------------------------------------------------- the setting
def test_default_is_auto_for_all_six_tasks(tmp_path):
    svc, *_ = service(tmp_path)
    assert svc.state()["thinking"] == {t: "auto" for t in THINKING_TASKS} and len(THINKING_TASKS) == 6
    assert svc.thinking_level("nope") == "auto" and svc.thinking_level(None) == "auto"


def test_a_partial_put_merges_and_stores_one_key(tmp_path):
    svc, s, *_ = service(tmp_path)
    svc.update({"thinking": {"cleanup": "off"}})
    svc.update({"thinking": {"documents": "high"}})
    assert svc.state()["thinking"] == {"cleanup": "off", "translate": "auto", "edit": "auto", "assistant": "auto",
                                       "summaries": "auto", "documents": "high"}
    assert [k for k, _ in s.writes if k == THINKING_SETTING] == [THINKING_SETTING, THINKING_SETTING]
    svc.update({"thinking": {"cleanup": "auto"}})
    assert svc.thinking_level("cleanup") == "auto"
    svc.update({"model": "m"})                                    # an unrelated save never touches it
    assert svc.thinking_level("documents") == "high"


@pytest.mark.parametrize("bad", [{"nope": "off"}, {"cleanup": "extreme"}, {"cleanup": None}, {"cleanup": 3}, "off",
                                 ["cleanup"], 5, {"cleanup": "off", "x": "off"}])
def test_bad_thinking_is_a_422_with_a_fixed_sentence_and_nothing_stored(tmp_path, bad):
    svc, s, *_ = service(tmp_path)
    with pytest.raises(TextModelError) as e:
        svc.update({"thinking": bad})
    assert e.value.status == 422 and str(e.value) == THINKING_BAD
    assert THINKING_SETTING not in s.data


def test_an_unknown_stored_value_reads_as_auto(tmp_path):
    svc, s, *_ = service(tmp_path, settings=FakeSettings(**{THINKING_SETTING: {"cleanup": "weird", "edit": "low", "x": "off"}}))
    assert svc.thinking_levels()["cleanup"] == "auto" and svc.thinking_levels()["edit"] == "low"
    s.data[THINKING_SETTING] = "garbage"
    assert svc.thinking_levels() == {t: "auto" for t in THINKING_TASKS}


async def test_the_api_round_trips_and_a_bad_body_never_echoes(make_harness):
    h = await make_harness()
    r = await h.client.put("/api/textmodel", json={"thinking": {"translate": "medium"}})
    assert r.status_code == 200 and r.json()["thinking"]["translate"] == "medium"
    assert (await h.client.get("/api/textmodel")).json()["thinking"]["translate"] == "medium"
    r = await h.client.put("/api/textmodel", json={"thinking": {"translate": "SECRET-LEVEL"}})
    assert r.status_code == 422 and "SECRET-LEVEL" not in r.text
    r = await h.client.put("/api/textmodel", json={"thinking": "off"})
    assert r.status_code == 422


# ---------------------------------------------------------------- support
def test_support_per_source(tmp_path):
    svc, *_ = service(tmp_path)
    assert svc.thinking_support() == "unknown"                    # LM Studio: until a level has been answered
    assert svc.thinking_support("builtin") == "no"


# ---------------------------------------------------------------- local requests
async def _ask(svc, task, **kw):
    with thinking_task(task):
        return await svc.generate("s", "u", max_tokens=100, **kw)


@pytest.mark.parametrize("level,field", [("off", "none"), ("low", "low"), ("medium", "medium"), ("high", "high")])
async def test_a_level_adds_reasoning_effort_for_that_task_only(tmp_path, level, field):
    transport, calls = thinking_server([("content", "ok")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": level}})
    await _ask(svc, "cleanup")
    assert calls[0]["reasoning_effort"] == field
    await _ask(svc, "translate")                                  # another task: still auto
    assert "reasoning_effort" not in calls[1]


async def test_auto_is_byte_for_byte_the_old_request(tmp_path):
    transport, calls = thinking_server([("content", "ok")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen"})
    await svc.generate("s", "u", max_tokens=100)                  # no task: the old call
    await _ask(svc, "cleanup")                                    # a task whose level is auto
    assert calls[0] == calls[1] == {"model": "qwen", "messages": [{"role": "system", "content": "s"},
                                                                   {"role": "user", "content": "u"}],
                                    "max_tokens": 100, "temperature": 0, "stream": False}


async def test_high_doubles_the_local_token_budget_and_the_others_do_not(tmp_path):
    transport, calls = thinking_server([("content", "ok")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "high", "translate": "medium"}})
    await _ask(svc, "cleanup")
    await _ask(svc, "translate")
    assert calls[0]["max_tokens"] == 100 * HIGH_TOKEN_FACTOR and calls[1]["max_tokens"] == 100


async def test_a_refusing_server_gets_one_retry_without_the_field_and_is_remembered(tmp_path, caplog):
    import logging
    caplog.set_level(logging.INFO)
    transport, calls = thinking_server([("status", 400, {"error": {"message": "unknown field reasoning_effort"}}),
                                        ("content", "ok")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "low"}})
    assert svc.thinking_support() == "unknown"
    assert await _ask(svc, "cleanup") == "ok"
    assert len(calls) == 2 and "reasoning_effort" in calls[0] and "reasoning_effort" not in calls[1]
    assert svc.thinking_support() == "no"
    assert len([r for r in caplog.records if "refused the thinking level" in r.getMessage()]) == 1
    await _ask(svc, "cleanup")                                    # remembered: the field is not sent again
    assert len(calls) == 3 and "reasoning_effort" not in calls[2]
    await _ask(svc, "cleanup", source=None)
    assert "unknown field" not in caplog.text                    # the server's own text is never logged


async def test_a_server_that_takes_the_level_is_remembered_as_supported(tmp_path):
    transport, calls = thinking_server([("content", "ok")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "off"}})
    await _ask(svc, "cleanup")
    assert svc.thinking_support() == "yes"


def _picky_server(refuses):
    """A fake LM Studio that answers 400 to any request carrying a field in `refuses` and 200 otherwise."""
    calls = []

    def handler(request):
        if request.url.path.endswith("/api/v1/models") or not request.content:
            return httpx.Response(404, json={"error": "not found"})
        body = json.loads(request.content)
        calls.append(body)
        if any(f in body for f in refuses):
            return httpx.Response(400, json={"error": {"message": "unknown field"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    return httpx.MockTransport(handler), calls


SCHEMA = {"type": "json_schema", "json_schema": {"name": "x", "schema": {}}}


async def test_a_server_that_refuses_only_response_format_keeps_the_level_and_marks_nothing(tmp_path):
    """The reviewed repro: both fields sent, only response_format refused. The level must survive."""
    transport, calls = _picky_server(["response_format"])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "medium"}})
    assert await _ask(svc, "cleanup", response_format=SCHEMA) == "ok"
    assert [("reasoning_effort" in c, "response_format" in c) for c in calls] == [(True, True), (False, True), (True, False)]
    assert "reasoning_effort" in calls[-1] and "response_format" not in calls[-1]
    assert svc.thinking_support() == "yes"                          # not remembered as refused


async def test_a_server_that_refuses_only_the_level_is_remembered_after_the_retry_works(tmp_path):
    transport, calls = _picky_server(["reasoning_effort"])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "low"}})
    assert await _ask(svc, "cleanup", response_format=SCHEMA) == "ok"
    assert "reasoning_effort" not in calls[-1] and "response_format" in calls[-1]      # the schema is kept
    assert svc.thinking_support() == "no"


async def test_both_refused_drops_both_and_remembers_the_level(tmp_path):
    transport, calls = _picky_server(["reasoning_effort", "response_format"])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "medium"}})
    assert await _ask(svc, "cleanup", response_format=SCHEMA) == "ok"
    assert "reasoning_effort" not in calls[-1] and "response_format" not in calls[-1]
    assert svc.thinking_support() == "no"


async def test_a_genuine_400_marks_nothing(tmp_path):
    transport, calls = thinking_server([("status", 400, {"error": {"message": "model not found"}})])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "low"}})
    with pytest.raises(TextModelError):
        await _ask(svc, "cleanup")
    assert svc.thinking_support() == "unknown" and len(calls) == 2           # one retry without the field, still 400


async def test_dropping_a_high_level_restores_the_normal_token_budget(tmp_path):
    transport, calls = _picky_server(["reasoning_effort"])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "high"}})
    await _ask(svc, "cleanup")
    assert calls[0]["max_tokens"] == 200 and calls[-1]["max_tokens"] == 100 and "reasoning_effort" not in calls[-1]


@pytest.mark.parametrize("code", [401, 403, 429, 500])
async def test_other_statuses_are_not_retried_without_the_field(tmp_path, code):
    transport, calls = thinking_server([("status", code, {"error": "x"})])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "low"}})
    with pytest.raises(TextModelError):
        await _ask(svc, "cleanup")
    assert len(calls) == 1 and svc.thinking_support() == "unknown"


async def test_a_reasoning_only_answer_still_gets_the_off_retry_with_a_level_set(tmp_path):
    transport, calls = thinking_server([("reasoning", "thinking…"), ("content", "answer")])
    svc, *_ = service(tmp_path, transport=transport)
    svc.update({"model": "qwen", "thinking": {"cleanup": "high"}})
    assert await _ask(svc, "cleanup") == "answer"
    assert calls[0]["reasoning_effort"] == "high" and calls[1]["reasoning_effort"] == "none"


async def test_the_builtin_never_sees_a_level(tmp_path):
    seen = []

    async def builtin_fn(system, user, max_tokens, timeout, model=None, unload_whisper=None):
        seen.append((max_tokens, model))
        return "built-in answer"

    svc, *_ = service(tmp_path, builtin_fn=builtin_fn)
    svc.update({"source": "builtin", "thinking": {"cleanup": "high"}})
    svc.builtin_ready = lambda: (True, None)
    svc.builtin = lambda: {"models": [], "available": True, "reason": None}
    svc.builtin_row = lambda b=None, key=None: {"id": "3.5-2b"}
    assert await _ask(svc, "cleanup") == "built-in answer"
    assert seen[0][0] == 100                                      # not doubled: the Built-in ignores the level
    assert svc.thinking_support() == "no"


# ---------------------------------------------------------------- cloud (the text model's cloud path)
class EffortClients:
    def __init__(self):
        self.calls = []

    async def generate(self, p, system, user, session=None, **kw):
        self.calls.append(kw)
        return "cloud text"


def _cloud(tmp_path, clients):
    svc, s, store, db = service(tmp_path, clients=clients)
    row = store.create(kind="openai", api_key="sk-test-0123456789abcdef", model="gpt-5")
    svc.update({"source": "cloud", "provider_id": row["id"], "cloud_allowed": True})
    return svc


async def test_cloud_passes_effort_only_when_it_is_not_auto(tmp_path):
    clients = EffortClients()
    svc = _cloud(tmp_path, clients)
    await _ask(svc, "cleanup")
    svc.update({"thinking": {"cleanup": "low"}})
    await _ask(svc, "cleanup")
    await _ask(svc, "translate")
    assert clients.calls == [{}, {"effort": "low"}, {}]
    assert svc.thinking_support() == "yes"


# ---------------------------------------------------------------- the provider SDKs
P_CLAUDE = {"id": "p1", "kind": "anthropic", "api_key": "sk-ant-test", "model": "claude-opus-5-5", "base_url": None}
P_OPENAI = {"id": "p2", "kind": "openai", "api_key": "sk-test", "model": "gpt-5", "base_url": None}
P_ZEN = {"id": "p3", "kind": "opencode_zen", "api_key": "k", "model": "kimi", "base_url": "https://opencode.ai/zen/v1"}


@pytest.mark.parametrize("effort,thinking,out", [
    ("auto", {"type": "adaptive"}, {"effort": "high"}),                # today, unchanged
    ("low", {"type": "adaptive"}, {"effort": "low"}),
    ("medium", {"type": "adaptive"}, {"effort": "medium"}),
    ("high", {"type": "adaptive"}, {"effort": "high"}),
    ("off", {"type": "disabled"}, None),
])
async def test_claude_levels(effort, thinking, out):
    fake = FakeAnthropic(good_response)
    c = ProviderClients(anthropic_factory=fake.factory)
    await c.generate(P_CLAUDE, "sys", "u", effort=effort)
    kw = fake.stream_calls[0]
    assert kw["thinking"] == thinking
    assert (kw.get("output_config")) == out
    assert ("output_config" in kw) == (out is not None)


async def test_claude_default_call_is_unchanged():
    fake = FakeAnthropic(good_response)
    await ProviderClients(anthropic_factory=fake.factory).generate(P_CLAUDE, "sys", "u")
    kw = fake.stream_calls[0]
    assert kw["thinking"] == {"type": "adaptive"} and kw["output_config"] == {"effort": "high"}


async def test_claude_refusal_retries_once_and_is_remembered():
    err = _status_error(anthropic.BadRequestError, 400)
    fake = FakeAnthropic(lambda kw: err if kw["thinking"] == {"type": "disabled"} else good_response(kw))
    c = ProviderClients(anthropic_factory=fake.factory)
    assert await c.generate(P_CLAUDE, "sys", "u", effort="off")
    assert [kw["thinking"]["type"] for kw in fake.stream_calls] == ["disabled", "adaptive"]
    assert c.effort_refused(P_CLAUDE)
    await c.generate(P_CLAUDE, "sys", "u", effort="off")             # remembered: straight to the default call
    assert [kw["thinking"]["type"] for kw in fake.stream_calls][2:] == ["adaptive"]


class RefusingOpenAI(FakeOpenAI):
    def __init__(self, status=400):
        super().__init__()
        self.status = status

    async def _create(self, **kw):
        if "reasoning_effort" in kw:
            self.calls.append(kw)
            import openai
            raise _status_error(openai.BadRequestError if self.status == 400 else openai.UnprocessableEntityError, self.status)
        return await super()._create(**kw)


@pytest.mark.parametrize("effort,sent", [("auto", None), ("off", "none"), ("low", "low"), ("high", "high")])
async def test_openai_family_levels(effort, sent):
    for p in (P_OPENAI, P_ZEN):
        fake = FakeOpenAI()
        await ProviderClients(openai_factory=fake.factory).generate(p, "sys", "u", effort=effort)
        if sent is None:
            assert "reasoning_effort" not in fake.calls[0]
        else:
            assert fake.calls[0]["reasoning_effort"] == sent


@pytest.mark.parametrize("status", [400, 422])
async def test_openai_refusal_retries_once_without_the_field_and_is_remembered(status):
    fake = RefusingOpenAI(status)
    c = ProviderClients(openai_factory=fake.factory)
    assert await c.generate(P_ZEN, "sys", "u", effort="low")
    assert ["reasoning_effort" in k for k in fake.calls] == [True, False]
    await c.generate(P_ZEN, "sys", "u", effort="low")
    assert ["reasoning_effort" in k for k in fake.calls] == [True, False, False]
    assert c.effort_refused(P_ZEN) and not c.effort_refused(P_OPENAI)


# ---------------------------------------------------------------- the callers: each names its task
async def _lm(make_harness, levels):
    bodies = []

    def handler(request):
        if request.url.path.endswith("/api/v1/models") or not request.content:
            return httpx.Response(404, json={"error": "not found"})
        body = json.loads(request.content)
        bodies.append(body)
        text = "[1] cleaned" if "numbered" in body["messages"][0]["content"].lower() or "[1]" in body["messages"][1]["content"] else "ok text"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})

    h = await make_harness(text_transport=httpx.MockTransport(handler))
    r = await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen", "thinking": levels})
    assert r.status_code == 200, r.text
    return h, bodies


async def test_translate_and_dictation_cleanup_and_edit_use_their_own_level(make_harness):
    levels = {"cleanup": "low", "translate": "medium", "edit": "high", "assistant": "off", "summaries": "low",
              "documents": "low"}
    h, bodies = await _lm(make_harness, levels)
    r = await h.client.post("/v1/text/translate", json={"text": "Good morning", "target": "fr", "source": "en"})
    assert r.status_code == 200, r.text
    assert bodies[-1]["reasoning_effort"] == "medium"
    r = await h.client.post("/v1/text/cleanup", json={"text": "um so hello there everyone", "style": "light", "language": "en"})
    assert r.status_code == 200, r.text
    assert bodies[-1]["reasoning_effort"] == "low"
    r = await h.client.post("/v1/text/edit", json={"text": "hey send me the file tmrw", "instruction": "make it formal",
                                                   "language": "en"})
    assert r.status_code == 200, r.text
    assert bodies[-1]["reasoning_effort"] == "high" and bodies[-1]["max_tokens"] > 0


async def test_every_caller_task_name_is_a_known_task():
    """The task names used by the callers are exactly the six the setting knows."""
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "whisper_app"
    used = set()
    for f in src.rglob("*.py"):
        used |= set(re.findall(r'thinking_task\("(\w+)"\)', f.read_text()))
    used |= set(re.findall(r'thinking="(\w+)"', (src / "assistant.py").read_text()))
    used.add("assistant")                                          # the _call default (routing, ask)
    used.add("documents")                                          # docs_gen passes its level as `effort`
    assert used == set(THINKING_TASKS)


async def test_documents_pass_their_effort_to_the_provider(make_harness, wav):
    from test_documents import add_provider, done_job, wait_docs
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-test-a1b2")
    job = await done_job(h, wav)
    assert (await h.client.put("/api/textmodel", json={"thinking": {"documents": "low"}})).status_code == 200
    assert (await h.client.post(f"/api/jobs/{job['id']}/documents")).status_code == 200
    assert (await wait_docs(h, job["id"]))["documents"]["status"] == "done"
    assert fake.stream_calls and all(kw["output_config"] == {"effort": "low"} for kw in fake.stream_calls)


async def test_a_genuine_claude_400_marks_nothing():
    err = _status_error(anthropic.BadRequestError, 400)
    fake = FakeAnthropic(lambda kw: err)
    c = ProviderClients(anthropic_factory=fake.factory)
    from whisper_app.providers import ProviderError
    with pytest.raises(ProviderError):
        await c.generate(P_CLAUDE, "sys", "u", effort="low")
    assert len(fake.stream_calls) == 2 and not c.effort_refused(P_CLAUDE)


async def test_a_genuine_openai_400_marks_nothing():
    import openai
    from whisper_app.providers import ProviderError

    class Always400(FakeOpenAI):
        async def _create(self, **kw):
            self.calls.append(kw)
            raise _status_error(openai.BadRequestError, 400)

    fake = Always400()
    c = ProviderClients(openai_factory=fake.factory)
    with pytest.raises(ProviderError):
        await c.generate(P_OPENAI, "sys", "u", effort="low")
    assert len(fake.calls) == 2 and not c.effort_refused(P_OPENAI)


async def test_auto_is_a_byte_identical_payload_for_openai_and_claude():
    fo = FakeOpenAI()
    await ProviderClients(openai_factory=fo.factory).generate(P_OPENAI, "sys", "u")
    await ProviderClients(openai_factory=FakeOpenAI().factory).generate(P_OPENAI, "sys", "u", effort="auto")
    assert fo.calls[0] == {"model": "gpt-5", "stream": True,
                           "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "u"}]}
    fc = FakeAnthropic(good_response)
    await ProviderClients(anthropic_factory=fc.factory).generate(P_CLAUDE, "sys", "u")
    kw = fc.stream_calls[0]
    assert {k: kw[k] for k in ("model", "max_tokens", "betas", "fallbacks", "thinking", "output_config", "system", "messages")} == {
        "model": "claude-opus-5-5", "max_tokens": 64000, "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default",
        "thinking": {"type": "adaptive"}, "output_config": {"effort": "high"},
        "system": [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": "u"}]}
