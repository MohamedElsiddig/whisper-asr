"""QA of the bug batch's BUG-8 review fixes in the LM Studio proxy (W1-W4 and S6), black box over the fakes.

The developer's own `test_bug_batch.py` has no test for these (only the grace env parse and the constants), so
they are pinned here. Fakes only (a card-aware fake LM Studio and a fake worker): no real LM Studio, no keys.
"""
import asyncio

import httpx
import pytest

from lmstudio_fakes import AUTH, FakeStream, asgi_client, chat_chunks, sse
from test_lm_proxy_handover import CardStudio, FakeWorker, MODEL, chat, make, settle, until

UNLOADED = sse({"error": {"message": "Model is unloaded."}})


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.0)
    monkeypatch.setattr("whisper_app.lm_proxy.RETRY_UNLOADED_WAIT_SEC", 0.0)


def _chat_calls(studio):
    return [r for r in studio.requests if r["path"].endswith("/v1/chat/completions")]


# ------------------------------------------------------------------ S6: one retry on "Model is unloaded."
async def test_s6_unloaded_answer_is_retried_once_and_the_caller_sees_the_good_answer():
    studio = CardStudio()
    n = {"i": 0}

    def factory(path, body):
        n["i"] += 1
        return FakeStream([UNLOADED]) if n["i"] == 1 else FakeStream(chat_chunks())
    studio.stream_factory = factory
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200
    assert b"Model is unloaded" not in r.content and b"HassTurnOn" in r.content
    assert len(_chat_calls(studio)) == 2


async def test_s6_a_second_unloaded_answer_is_passed_through_not_retried_forever():
    studio = CardStudio()
    studio.stream_factory = lambda path, body: FakeStream([UNLOADED])
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200 and b"Model is unloaded" in r.content
    assert len(_chat_calls(studio)) == 2                       # exactly one retry


async def test_s6_a_normal_answer_is_never_retried_and_arrives_byte_for_byte():
    studio = CardStudio()
    studio.stream_factory = lambda path, body: FakeStream(chat_chunks())
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.content == b"".join(chat_chunks())
    assert len(_chat_calls(studio)) == 1


async def test_s6_a_non_streaming_unloaded_body_is_retried_too():
    studio = CardStudio()
    calls = {"i": 0}
    orig = studio.handler

    async def handler(request):
        if request.url.path.endswith("/v1/chat/completions"):
            calls["i"] += 1
            if calls["i"] == 1:
                return httpx.Response(200, content=b'event: error\ndata: {"error":"Model is unloaded."}\n\n')
        return await orig(request)
    studio.transport = httpx.MockTransport(handler)
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 200 and b"unloaded" not in r.content and calls["i"] == 2


# ------------------------------------------------------------------ W1: a carried release survives an early return
async def test_w1_carried_release_is_not_lost_when_the_handover_prepare_returns_early(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.3)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200   # loads inst-jit
        worker.shared = False                       # the second request's prepare returns early (not one machine)
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        worker.shared = True
        await until(lambda: studio.unloads, timeout=3)
    assert studio.unloads == ["inst-jit"]           # still released: the second request inherited the release


# ------------------------------------------------------------------ W2: a follow-up that fails before the answer
async def test_w2_carried_release_is_scheduled_even_when_the_follow_up_fails_before_an_answer(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.5)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200   # loads inst-jit
        studio.fail["/v1/chat/completions"] = "connect_error"      # the follow-up's upstream is down
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
        assert r.status_code >= 500
        studio.fail.clear()
        await until(lambda: studio.unloads, timeout=4)
    assert studio.unloads == ["inst-jit"]


# ------------------------------------------------------------------ W3 / W4: overlapping requests
async def _overlap(monkeypatch, grace: float, b_finishes_after: float):
    """A loads the model; B starts while A runs (it sees the model resident); A ends first; B ends `b_finishes_after`
    seconds later. Returns the studio."""
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", grace)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    g = [asyncio.Event(), asyncio.Event()]
    n = {"i": 0}

    def factory(path, body):
        i = n["i"]
        n["i"] += 1
        return FakeStream(chat_chunks(), gates={0: g[i]}) if i < 2 else FakeStream(chat_chunks())
    studio.stream_factory = factory
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        t1 = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True)))
        await until(lambda: n["i"] >= 1)
        t2 = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True)))
        await until(lambda: n["i"] >= 2)
        g[0].set()
        await t1
        await asyncio.sleep(b_finishes_after)
        g[1].set()
        await t2
        await until(lambda: not proxy._handover_tasks and not proxy._pending_release, timeout=grace + 3)
    return studio


async def test_w4_overlapping_turns_that_end_within_the_grace_release_exactly_once(monkeypatch):
    studio = await _overlap(monkeypatch, grace=0.6, b_finishes_after=0.1)
    assert studio.instances[MODEL] == [], "the model the proxy loaded was left resident"
    assert studio.unloads.count("inst-jit") == 1


async def test_w3_overlapping_turns_where_the_second_ends_after_the_first_ones_grace_still_release(monkeypatch):
    studio = await _overlap(monkeypatch, grace=0.2, b_finishes_after=0.6)
    assert studio.instances[MODEL] == [], "left resident: nobody released it after the last overlapping turn"


# ------------------------------------------------------------------ review W3: "Model is unloaded." only as an error
def _peek(chunk: bytes):
    from whisper_app.lm_proxy import _Peek
    return _Peek(None, chunk, None)


def test_w3_unloaded_counts_only_as_an_error_frame_or_body():
    assert _peek(b'event: error\ndata: {"error":"Model is unloaded."}\n\n').unloaded()
    assert _peek(UNLOADED).unloaded()                                  # a data frame whose payload has an `error` key
    assert _peek(b'{"error":{"message":"Model is unloaded."}}').unloaded()


def test_w3_the_same_words_in_a_normal_answer_are_never_an_error():
    delta = b'data: {"choices":[{"delta":{"content":"The log says Model is unloaded. so I reloaded it"}}]}\n\n'
    assert not _peek(delta).unloaded()
    assert not _peek(b'{"choices":[{"message":{"content":"Model is unloaded."}}]}').unloaded()
    assert not _peek(b"Model is unloaded.").unloaded()


# ------------------------------------------------------------------ review W4: the retry's connection is closed on cancel
async def test_w4_a_cancel_during_the_retry_closes_the_second_response(monkeypatch):
    from types import SimpleNamespace
    closed = []

    class Resp:
        def __init__(self, n, status=200):
            self.n, self.status_code = n, status

        def aiter_bytes(self):
            async def gen():
                yield UNLOADED
            return gen()

        async def aclose(self):
            closed.append(self.n)

    proxy, _ = make(CardStudio(), FakeWorker())
    again = Resp("again")

    async def fake_open(*a, **k):
        return again

    async def cancelled_read(cls, resp, clock, deadline):
        if resp is again:
            raise asyncio.CancelledError
        return cls(resp.aiter_bytes(), UNLOADED, None)

    from whisper_app.lm_proxy import _Peek
    monkeypatch.setattr(proxy, "_open", fake_open)
    monkeypatch.setattr(_Peek, "read", classmethod(cancelled_read))
    turn = SimpleNamespace(t0=proxy.clock(), rid="r")
    with pytest.raises(asyncio.CancelledError):
        await proxy._peek_unloaded(Resp("first"), None, "u", {}, b"", turn, 1.0)
    assert closed == ["first", "again"]


# ------------------------------------------------------------------ QA W3 variants: the last turn to end releases
async def test_w3_three_overlapping_turns_release_exactly_once_after_the_last(monkeypatch):
    studio = await _overlap(monkeypatch, grace=0.2, b_finishes_after=0.5)
    assert studio.unloads.count("inst-jit") == 1


# ------------------------------------------------------------------ review W2: protected wins over the proxy's own release
async def test_w2_a_protected_model_the_proxy_loaded_is_not_released_after_the_answer():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True                                 # the proxy makes LM Studio load it: it would be ours
    proxy, _ = make(studio, worker)
    proxy.handover.protected = lambda: {MODEL}
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        await asyncio.sleep(0.1)
        await settle(proxy)
    assert studio.unloads == [], "a protected model was unloaded by the proxy's own release"


async def test_w2_an_unprotected_model_is_still_released():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    proxy.handover.protected = lambda: {"some-other-model"}
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        await until(lambda: studio.unloads, timeout=2)
    assert studio.unloads == ["inst-jit"]
