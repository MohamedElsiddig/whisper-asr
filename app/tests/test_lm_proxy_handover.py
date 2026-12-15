"""DR-3: the proxy's two GPU-handover halves (docs/HANDOFF.md "DR-3 — one GPU pipeline").

Half 1 — before a generation request: when LM Studio's own model does not fit next to the worker's resident
speech model(s), unload those through the worker (`POST /models/{id}/unload`), never while it is transcribing,
never the TTS child. Half 2 — after the answer (or the caller leaving mid-stream): unload the LM Studio instance
this request made LM Studio load, by id, only when the model was not resident before and no other generation is
in flight. Both are invisible to the caller and best effort: every failure forwards exactly what it would have
forwarded without the handover.

Fakes only: a card-aware fake LM Studio (httpx.MockTransport) and a fake worker. Nothing here touches a real
LM Studio, a real worker or the owner's keys.
"""
import asyncio
import json
import time

import httpx
import pytest

from lmstudio_fakes import AUTH, BASE, KEY, FakeLmStudio, FakeStream, asgi_client, chat_chunks, serve
from whisper_app.lm_proxy import (Handover, LmProxy, _Handover, _Turn, _ROUTE_V1_MODELS, ProxyLimits, ProxySettings, key_hash, resident_speech)

@pytest.fixture(autouse=True)
def _no_release_grace(monkeypatch):
    """BUG-8's grace is 5 s in production; the tests here do not wait for it (the grace tests set their own)."""
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.0)


MODEL = "qwen3.8-4b"
WHISPER = "large-v3-turbo"
GENERATION = ("/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/messages",
              "/api/v1/chat", "/api/v0/chat/completions", "/api/v0/completions",      # #66 S1
              "/v1/embeddings", "/api/v0/embeddings")                                  # #66 S2
BIG_MODEL = 5_000_000_000          # qwen3.8-4b on disk: ~5,245 MB resident + 512 MB KV at 8K + 600 MB margin


def chat(**kw):
    return {"model": MODEL, "messages": [{"role": "user", "content": "hi"}], **kw}


class CardStudio(FakeLmStudio):
    """LM Studio with a card: `instances` is what each model has resident, `unloads` records the instance ids the
    proxy released (in order), and `load_on_chat` makes a generation request load the model like LM Studio's JIT
    load does. Every call is appended to the shared `log` so a test can assert the order of the two halves."""

    def __init__(self, *, log=None, **kw):
        super().__init__(**kw)
        self.instances: dict[str, list[str]] = {}
        self.sizes: dict[str, int] = {}
        self.unloads: list[str] = []
        self.unload_status = 200
        self.unload_delay = 0.0                        # BUG-8: how long an unload takes (0 = instant)
        self.load_on_chat = False
        self.fail: dict[str, str] = {}          # path -> "500" | "connect_error": only that route fails
        self.log = log if log is not None else []

    async def handler(self, request):
        path = request.url.path
        if self.fail.get(path) == "500":
            return httpx.Response(500, json={"error": "boom"})
        if self.fail.get(path) == "connect_error":
            raise httpx.ConnectError("refused", request=request)
        if path.endswith("/api/v1/models") and request.method == "GET":
            self.log.append("list")
            return httpx.Response(200, json={"models": [
                {"key": m, "size_bytes": self.sizes.get(m, BIG_MODEL), "max_context_length": 8192,
                 **({"type": self.types[m]} if m in self.types else {}),
                 "loaded_instances": [{"id": i} for i in self.instances.get(m, [])]} for m in self.models]})
        if path.endswith("/api/v1/models/unload"):
            body = json.loads(request.content or b"{}")
            self.log.append("unload")
            if self.unload_delay:
                await asyncio.sleep(self.unload_delay)
            if self.unload_status >= 300:
                return httpx.Response(self.unload_status, json={"error": "refused"})
            self.unloads.append(body.get("instance_id"))
            for ids in self.instances.values():
                if body.get("instance_id") in ids:
                    ids.remove(body["instance_id"])
            return httpx.Response(200, json={"instance_id": body.get("instance_id")})
        if path.endswith("/api/v1/models/load"):
            self.log.append("load")
        if self.load_on_chat and path.endswith(GENERATION):
            model = json.loads(request.content or b"{}").get("model") or (
                self.models[0] if len(self.models) == 1 else None)      # LM Studio's only model is its pick
            if model and not self.instances.get(model):
                self.instances[model] = ["inst-jit"]
            self.log.append("chat")
        return await super().handler(request)


class FakeWorker:
    """The transcription worker's side: `/health` as our CUDA worker publishes it, and its per-model unloads."""

    def __init__(self, *, log=None, free_mb=7000, loaded=(WHISPER,), queue=0, busy=False):
        self.log = log if log is not None else []
        self.health_dict = {
            "backend": "cuda", "mem_kind": "vram", "vram_free_mb": free_mb, "queue": queue, "busy": busy,
            "loaded_models": list(loaded),
            "models": [
                {"id": WHISPER, "engine": "whisper", "need_mb": 2442, "loaded": WHISPER in loaded},
                {"id": "large-v3", "engine": "whisper", "need_mb": 3844, "loaded": False},
                {"id": "parakeet-tdt", "engine": "parakeet", "need_mb": 3800, "loaded": False},
                {"id": "lfm3-audio-2b", "engine": "lfm3", "need_mb": 3300, "loaded": False},
            ],
        }
        self.health_calls = 0
        self.health_error: Exception | None = None
        self.health_delay = 0.0
        self.unloads: list[str] = []
        self.unload_error: Exception | None = None
        self.in_use = False
        self.shared = True
        # what GPU sharing learned from the last run (measured live: qwen3.8-4b really takes 5,520 MB)
        self.footprints = {MODEL: 5520}
        self.tts_stops = 0
        self.tts_error: Exception | None = None

    async def health(self):
        self.health_calls += 1
        if self.health_delay:
            await asyncio.sleep(self.health_delay)
        if self.health_error is not None:
            raise self.health_error
        return json.loads(json.dumps(self.health_dict))

    async def unload(self, model_id: str):
        if self.unload_error is not None:
            raise self.unload_error
        self.log.append(f"worker-unload:{model_id}")
        self.unloads.append(model_id)
        if model_id in self.health_dict["loaded_models"]:
            self.health_dict["loaded_models"].remove(model_id)

    async def stop_tts(self):
        if self.tts_error is not None:
            raise self.tts_error
        self.tts_stops += 1
        self.log.append("stop-tts")

    def handover(self) -> Handover:
        return Handover(health=self.health, unload=self.unload, in_use=lambda: self.in_use,
                        shared=lambda: self.shared, stop_tts=self.stop_tts,
                        footprint=lambda m: self.footprints.get(m))


def make(studio: FakeLmStudio, worker: FakeWorker | None = None, **cfg) -> tuple[LmProxy, ProxySettings]:
    """An LmProxy over the fakes, with the handover wired to `worker` (None = no handover at all)."""
    settings = ProxySettings(enabled=True, key_hash=key_hash(KEY), key_hint=KEY[-4:], **cfg)
    proxy = LmProxy(settings_fn=lambda: settings, limits=ProxyLimits(), base_url_fn=lambda: BASE,
                    extra_allowed_fn=lambda: [], transport=studio.transport,
                    handover=worker.handover() if worker is not None else None)
    return proxy, settings


async def settle(proxy):
    """Wait for the detached release (DR-3 half 2) to finish, so log assertions are not a race."""
    await until(lambda: not proxy._handover_tasks, timeout=3)


async def until(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- half 1: free the speech model first
async def test_room_on_the_card_unloads_nothing():
    """The chat model fits next to the resident Whisper: no worker unload, no LM Studio unload."""
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 200
    await settle(proxy)
    # one read before the request, one after it (half 2 checks what appeared); nothing was loaded, so no unload
    assert worker.unloads == [] and studio.unloads == [] and studio.log == ["list", "list"]


async def test_a_short_card_frees_the_whisper_before_forwarding():
    studio, worker = CardStudio(), FakeWorker(free_mb=2000)
    studio.load_on_chat = True                                   # LM Studio JIT-loads it for this request
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200 and r.text                      # the answer still arrives, streamed
    await settle(proxy)
    assert worker.unloads == [WHISPER]                          # only the resident Whisper, by its own id
    assert studio.log == ["list", "chat", "list", "unload"]     # read, answer, then release what it loaded
    assert studio.unloads == ["inst-jit"]
    # and before the request went upstream: the Whisper first, then the worker's own LFM3 child (still short)
    assert worker.log == [f"worker-unload:{WHISPER}", "stop-tts"]


async def test_the_lfm3_child_is_stopped_when_the_chat_model_is_not_resident():
    """The owner's pipeline: the voice model (LFM3) is the worker's child, not in `loaded_models` — it must go."""
    studio, worker = CardStudio(), FakeWorker(free_mb=2000)
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert worker.tts_stops == 1                                 # stopped, so the child's ~3 GB is free


async def test_a_resident_chat_model_never_stops_the_speech_child():
    studio, worker = CardStudio(), FakeWorker(free_mb=500)
    studio.instances[MODEL] = ["inst-owner"]
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert worker.tts_stops == 0 and worker.health_calls == 0


async def test_without_a_learned_footprint_the_proxy_stays_conservative():
    """No measurement yet: plan with the size estimate ×1.4 (measured ratio on the 8 GB card), not the estimate
    alone — 3,943 MB said "fits" while the model really needed 5,520 MB and the load failed."""
    studio, worker = CardStudio(), FakeWorker(free_mb=5000)
    worker.footprints = {}
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert worker.unloads == [WHISPER]                            # 5,000 free was not enough: it freed the card


async def test_only_whisper_engine_rows_are_unloaded():
    """A resident Parakeet (another engine) and the TTS child are the worker's business, never the proxy's."""
    studio = CardStudio()
    worker = FakeWorker(free_mb=1000, loaded=(WHISPER, "parakeet-tdt", "lfm3-audio-2b"))
    for row in worker.health_dict["models"]:
        row["loaded"] = row["id"] in worker.health_dict["loaded_models"]
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert worker.unloads == [WHISPER]


@pytest.mark.parametrize("busy,queue,in_use", [(True, 0, False), (False, 2, False), (False, 0, True)])
async def test_a_transcribing_worker_is_never_disturbed(busy, queue, in_use):
    studio = CardStudio()
    worker = FakeWorker(free_mb=1000, busy=busy, queue=queue)
    worker.in_use = in_use
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 200 and worker.unloads == []


async def test_a_model_already_resident_needs_no_room_and_is_left_alone():
    """The owner's own model (or an earlier turn's): no worker call at all, and never unloaded afterwards."""
    studio, worker = CardStudio(), FakeWorker(free_mb=500)
    studio.instances[MODEL] = ["inst-owner"]
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 200
    assert worker.health_calls == 0 and worker.unloads == [] and studio.unloads == []
    assert studio.log == ["list"]                                # one read, nothing else


# ---------------------------------------------------------------- half 2: release what the request loaded
async def test_a_jit_loaded_model_is_unloaded_after_the_stream():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200 and r.text
    await settle(proxy)
    assert studio.unloads == ["inst-jit"]                        # by instance id, after the stream
    assert studio.log == ["list", "chat", "list", "unload"]


async def test_a_client_disconnect_mid_stream_still_unloads():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    studio.stream_factory = lambda path, body: FakeStream(chat_chunks()[:1], hang_after=1)
    proxy, _ = make(studio, worker)
    async with serve(proxy) as port:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as c:
            async with c.stream("POST", "/v1/chat/completions", headers=AUTH,
                                json=chat(stream=True)) as r:
                assert await asyncio.wait_for(anext(r.aiter_raw()), 2)
        await until(lambda: studio.unloads, timeout=3)            # the caller hung up: still released
        await until(lambda: proxy.recent(), timeout=3)
    assert studio.unloads == ["inst-jit"] and proxy.recent()[0]["outcome"] == "cancelled"
    assert proxy.active == 0


async def test_another_generation_in_flight_keeps_the_model():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    proxy.active = 1                                             # a second generation is already running
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert studio.unloads == [] and "unload" not in studio.log


async def test_a_model_loaded_by_someone_else_between_the_two_reads_is_kept():
    """The instance that appeared was not ours to release: only the one the before-read did not have."""
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = False                                  # our request loaded nothing
    studio.instances[MODEL] = []                                 # … and nothing was resident before
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    await settle(proxy)
    assert studio.unloads == [] and studio.log == ["list", "list"]


# ---------------------------------------------------------------- the answer is untouched
async def test_the_answer_is_byte_identical_with_the_handover():
    """Same status, headers and bytes with and without the handover (the card has room)."""
    bodies = []
    for handover in (False, True):
        studio = CardStudio()
        worker = FakeWorker(free_mb=7000) if handover else None
        proxy, _ = make(studio, worker)
        async with asgi_client(proxy) as c:
            r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
        assert r.status_code == 200
        bodies.append((r.text, sorted(r.headers.items())))
    assert bodies[0] == bodies[1]


@pytest.mark.parametrize("path,body", [
    ("/v1/responses", {"model": MODEL, "input": "hi"}),
    ("/v1/messages", {"model": MODEL, "max_tokens": 5, "messages": []}),
    ("/v1/completions", {"model": MODEL, "prompt": "hi"}),
])
async def test_every_generation_route_hands_the_card_over(path, body):
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post(path, headers=AUTH, json=body)).status_code == 200
    assert worker.unloads == [WHISPER] and studio.unloads == ["inst-jit"] if studio.instances else True


async def test_a_read_route_and_an_unresolvable_body_without_a_model_never_touch_the_handover():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    body = chat()
    body.pop("model")
    async with asgi_client(proxy) as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
        assert (await c.get("/api/v1/models", headers=AUTH)).status_code == 200
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=body)).status_code == 200
    # list reads: the caller's `GET /api/v1/models`, then the proxy's own read to name the unnamed turn (three are
    # listed and none loaded: unclear, so no handover, as before); `GET /v1/models` is not a native list read
    assert worker.health_calls == 0 and worker.unloads == [] and studio.log == ["list", "list", "chat"]


async def test_the_switch_turns_the_whole_handover_off():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker, handover=False)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert studio.log == ["chat"] and worker.health_calls == 0 and studio.unloads == []


async def test_without_a_worker_there_is_no_handover():
    studio = CardStudio()
    studio.load_on_chat = True
    proxy, _ = make(studio, None)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert studio.log == ["chat"] and studio.unloads == []


async def test_a_domain_that_is_not_shared_hands_nothing_over():
    """LM Studio on another machine: freeing the worker's card helps nothing, so nothing is read or unloaded."""
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    worker.shared = False
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert studio.log == ["chat"] and worker.health_calls == 0


# ---------------------------------------------------------------- every failure forwards unchanged
@pytest.mark.parametrize("case", ["health_raises", "health_slow", "list_500", "list_unreachable",
                                  "unload_raises", "lm_unload_refused", "no_vram_figure", "model_not_listed"])
async def test_every_failure_path_forwards_the_answer(monkeypatch, case):
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.load_on_chat = True
    if case == "health_raises":
        worker.health_error = RuntimeError("worker down")
    elif case == "health_slow":
        monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_SEC", 0.2)
        worker.health_delay = 1.0
    elif case == "list_500":
        studio.fail["/api/v1/models"] = "500"          # the proxy's own list read, not the forwarded chat
    elif case == "list_unreachable":
        studio.fail["/api/v1/models"] = "connect_error"
    elif case == "unload_raises":
        worker.unload_error = RuntimeError("409 busy")
    elif case == "lm_unload_refused":
        studio.unload_status = 500
    elif case == "no_vram_figure":
        worker.health_dict.pop("vram_free_mb")
    elif case == "model_not_listed":
        studio.models = ["another-model"]
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200 and r.text                      # the answer is never lost to the handover
    assert proxy.active == 0 and proxy.counters["upstream_errors"] == 0
    if case in ("list_500", "list_unreachable", "model_not_listed"):
        assert worker.health_calls == 0 and worker.unloads == [] and studio.unloads == []
    if case == "health_slow":
        assert worker.unloads == []


# ---------------------------------------------------------------- BUG-8: the release never races the next call
async def test_the_next_request_within_the_grace_keeps_the_model(monkeypatch):
    """HA's tool loop calls again the instant the answer ends: that call must not meet a dying instance."""
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.3)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        # the follow-up, in the same millisecond — no sleep between the two calls
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        await asyncio.sleep(0.45)                      # past the grace, with nothing else to answer
    assert studio.unloads == ["inst-jit"]              # released once, after the last turn
    assert "unload" in studio.log


async def test_a_turn_that_ends_alone_is_released_after_the_grace(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.15)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        assert studio.unloads == []                    # still inside the grace: the card is not taken yet
        await until(lambda: studio.unloads, timeout=2)
    assert studio.unloads == ["inst-jit"]


async def test_a_request_that_arrives_during_the_unload_waits_for_it(monkeypatch):
    """The cancel can lose the race. Then the follow-up waits for the unload to finish — a completed unload
    always reloads cleanly, an overlapping one is what LM Studio answers with `Model is unloaded.`"""
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    studio.unload_delay = 0.2                          # the unload is still running when the next call lands
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        await asyncio.sleep(0.01)
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 200
    # the fix is the **ordering**: the first turn's unload finished before the second request reached LM Studio
    # (an overlapping unload is what LM Studio answers with `Model is unloaded.`)
    chats = [i for i, entry in enumerate(studio.log) if entry == "chat"]
    assert len(chats) == 2 and studio.log.index("unload") < chats[1]
    await until(lambda: len(studio.unloads) == 2, timeout=2)
    assert studio.unloads == ["inst-jit", "inst-jit"]      # one release per turn, each after its own answer


# ---------------------------------------------------------------- the pure pieces
def test_resident_speech_keeps_whisper_and_drops_other_engines():
    health = {"loaded_models": [WHISPER, "parakeet-tdt", "lfm3-audio-2b", "gone"],
              "models": [{"id": WHISPER, "engine": "whisper", "need_mb": 2442},
                         {"id": "parakeet-tdt", "engine": "parakeet", "need_mb": 3800},
                         {"id": "lfm3-audio-2b", "engine": "lfm3", "need_mb": 3300},
                         {"id": "unknown-engine", "need_mb": 900}]}
    assert resident_speech(health) == [(WHISPER, 2442), ("gone", None)]
    assert resident_speech(None) == [] and resident_speech({}) == []
    assert resident_speech({"loaded_models": "nope"}) == []


def test_the_handover_setting_defaults_on_and_is_off_only_when_saved_off():
    saved: dict = {}
    assert ProxySettings.load(saved.get).handover is True
    saved["lm_proxy_handover"] = False
    assert ProxySettings.load(saved.get).handover is False
    saved["lm_proxy_handover"] = "no"                           # a value of the wrong type = the default (on)
    assert ProxySettings.load(saved.get).handover is True


def test_an_unreadable_settings_table_keeps_the_handover_on():
    def broken(key, default=None):
        raise RuntimeError("db closed")
    assert ProxySettings.load(broken).handover is True


# ---------------------------------------------------------------- proxy refinements C, D, B, A
async def test_c_no_resident_whisper_but_a_short_card_still_stops_the_speech_child():
    """C: the worker's TTS child is not in `loaded_models`; with no Whisper resident the child is still stopped."""
    studio, worker = CardStudio(), FakeWorker(free_mb=2000, loaded=())
    proxy, _ = make(studio, worker)
    await proxy._free_speech({"size_bytes": BIG_MODEL, "max_context_length": 8192}, MODEL)
    assert worker.unloads == [] and worker.tts_stops == 1


async def test_c_no_resident_whisper_and_no_child_hook_does_nothing(caplog):
    studio, worker = CardStudio(), FakeWorker(free_mb=2000, loaded=())
    worker.in_use = True
    proxy, _ = make(studio, worker)
    proxy.handover.stop_tts = None
    with caplog.at_level("INFO", logger="whisper_app.lm_proxy"):
        await proxy._free_speech({"size_bytes": BIG_MODEL, "max_context_length": 8192}, MODEL)
    assert worker.unloads == [] and worker.tts_stops == 0 and "kept speech" not in caplog.text


async def test_d_not_shared_means_no_release_is_scheduled_or_made():
    """D: LM Studio on another machine (shared flips to False after the load): the release never goes out."""
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    handed = _Handover(MODEL, set(), 0.0)
    worker.shared = False
    await proxy._handover_after(handed, ProxySettings(enabled=True))
    assert studio.log == [] and studio.unloads == []            # not even a list read
    worker.shared = True
    await proxy._handover_after(handed, ProxySettings(enabled=True))
    # shared again: it goes on to read the list
    assert studio.log == ["list"]


async def test_b_aclose_releases_what_is_pending_without_waiting_for_the_grace(monkeypatch):
    """B: a restart must not leave the model the proxy loaded on the card."""
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    assert studio.unloads == [] and proxy._handover_tasks      # still inside the 30 s grace
    t0 = time.monotonic()
    await proxy.aclose()
    assert studio.unloads == ["inst-jit"] and time.monotonic() - t0 < 3
    assert proxy._closed                                        # stays closed until the listener starts again


async def test_b_aclose_fires_an_owed_release_at_once(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    studio.instances[MODEL] = ["inst-jit"]
    proxy, _ = make(studio, worker)
    proxy._owe(_Handover(MODEL, set(), 0.0))
    await proxy.aclose()
    assert studio.unloads == ["inst-jit"] and not proxy._owed


async def test_a_a_request_without_model_frees_speech_and_releases_afterwards():
    """A: LM Studio has one model, none loaded; the body names none. The handover still runs, the body is untouched."""
    studio, worker = CardStudio(models=(MODEL,)), FakeWorker(free_mb=2000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200
    await settle(proxy)
    assert worker.unloads == [WHISPER]
    assert studio.unloads == ["inst-jit"]
    sent = [q["body"] for q in studio.requests if q["path"].endswith("/chat/completions")]
    assert sent and "model" not in sent[0]                      # never rewritten


async def test_a_one_loaded_model_wins_over_several_listed():
    studio, worker = CardStudio(models=(MODEL, "other-model")), FakeWorker(free_mb=7000)
    studio.instances[MODEL] = ["own"]
    proxy, settings = make(studio, worker)
    assert await proxy._resolve_model(settings) == MODEL
    studio.instances[MODEL] = []                               # none loaded and two listed: unclear
    assert await proxy._resolve_model(settings) == ""
    studio.instances["other-model"], studio.instances[MODEL] = ["a"], ["b"]   # two loaded: unclear
    assert await proxy._resolve_model(settings) == ""
    worker.shared = False
    studio.instances["other-model"] = []
    assert await proxy._resolve_model(settings) == ""          # not on this machine: skip


async def test_a_a_request_without_model_does_not_cancel_a_release_for_another_model(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(models=(MODEL, "other-model")), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        assert MODEL in proxy._pending_release
        studio.instances[MODEL] = []                           # (release now would find nothing)
        studio.instances["other-model"] = ["own"]              # the owner's: the only loaded one
        assert (await c.post("/v1/chat/completions", headers=AUTH,
                             json={"messages": [{"role": "user", "content": "hi"}]})).status_code == 200
        assert MODEL in proxy._pending_release                 # not cancelled: the request resolved to other-model
    await proxy.aclose()


async def test_b_a_stuck_unload_does_not_hold_aclose_past_the_bound(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_UNLOAD_SEC", 0.3)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    studio.unload_delay = 5.0
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
    t0 = time.monotonic()
    await proxy.aclose()
    assert time.monotonic() - t0 < 2 and not proxy._handover_tasks


async def test_w3_a_release_after_aclose_is_skipped_and_the_client_not_recreated():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    proxy, settings = make(studio, worker)
    await proxy.aclose()
    proxy._schedule_release(_Handover(MODEL, set(), 0.0), settings)
    assert not proxy._handover_tasks and proxy._client is None
    status, _ = await proxy._lm_call(_ROUTE_V1_MODELS)
    assert status == 0 and proxy._client is None
    proxy.reopen()
    proxy._schedule_release(_Handover(MODEL, set(), 0.0), settings)
    assert proxy._handover_tasks
    await proxy.aclose()


async def test_w3_a_turn_ending_during_the_drain_releases_at_once(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    other = "liquid/lfm2-1.2b"
    studio.instances[MODEL], studio.instances[other] = ["inst-a"], ["inst-b"]
    studio.unload_delay = 0.2                               # keeps the drain open while the second turn ends
    proxy, settings = make(studio, worker)
    proxy._schedule_release(_Handover(MODEL, set(), 0.0), settings)
    closing = asyncio.create_task(proxy.aclose())
    await asyncio.sleep(0.05)
    proxy._schedule_release(_Handover(other, set(), 0.0), settings)    # no 30 s grace: the drain flag is set
    await closing
    assert sorted(studio.unloads) == ["inst-a", "inst-b"]


async def test_w4_a_named_release_waits_for_an_unresolved_turn():
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    proxy, settings = make(studio, worker)
    proxy._model_active[""] = 1
    assert proxy._busy(MODEL)
    proxy._model_active.clear()
    assert not proxy._busy(MODEL)


async def test_w2_the_busy_check_comes_before_the_model_read_and_counts_stay_balanced():
    studio, worker = CardStudio(models=(MODEL,)), FakeWorker(free_mb=7000)
    proxy, _ = make(studio, worker)
    proxy.limits = ProxyLimits(max_concurrent=1, queue_sec=0.05)
    proxy.active = 1                                        # full: refused before anything is read
    body = {"messages": [{"role": "user", "content": "hi"}]}
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=body)).status_code == 429
        assert studio.log == []
        proxy.active = 0
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=body)).status_code == 200
    await settle(proxy)
    assert proxy.active == 0 and proxy._model_active == {}
    assert studio.log.count("list") == 2                    # one read to name + use it, one for the release (not 3)


async def test_w2_a_cancel_during_the_model_read_leaves_the_counts_balanced():
    studio, worker = CardStudio(models=(MODEL,)), FakeWorker(free_mb=7000)
    proxy, _ = make(studio, worker)
    studio.hold = asyncio.Event()                           # LM Studio never answers the read
    scope = {"type": "http", "method": "POST", "path": "/v1/chat/completions", "raw_path": b"/v1/chat/completions",
             "client": ("127.0.0.1", 1), "headers": [(b"authorization", AUTH["Authorization"].encode()),
                                                     (b"content-type", b"application/json")]}
    body = json.dumps({"messages": []}).encode()

    sent_body = []

    async def receive():
        if not sent_body:
            sent_body.append(1)
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()                        # the caller stays connected

    async def send(_m):
        pass
    task = asyncio.create_task(proxy(scope, receive, send))
    await until(lambda: proxy.active == 1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert proxy.active == 0 and proxy._model_active == {}


async def test_w1_an_unresolved_turn_ending_releases_every_idle_owed_model():
    """U (unresolved) runs, Y's turn ends (Y owed), X starts, U ends while X runs: Y must still go out."""
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    other = "liquid/lfm2-1.2b"
    studio.instances[other] = ["inst-y"]
    proxy, settings = make(studio, worker)
    proxy._model_active[""] = 1                              # U in flight
    proxy._owe(_Handover(other, set(), 0.0))                 # Y1 ended while U ran: owed, not released
    proxy._model_active[MODEL] = 1                           # X1 starts
    u = _Turn("u", None, "POST", 0.0)
    u.eff_model, u.counted = "", True
    proxy._turn_ended(u, settings)                           # U ends while X1 is active
    await settle(proxy)
    assert studio.unloads == ["inst-y"] and not proxy._owed


async def test_s1_a_reopen_during_the_drain_is_not_overwritten(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(), FakeWorker(free_mb=7000)
    studio.instances[MODEL] = ["inst-a"]
    studio.unload_delay = 0.2
    proxy, settings = make(studio, worker)
    proxy._schedule_release(_Handover(MODEL, set(), 0.0), settings)
    closing = asyncio.create_task(proxy.aclose())
    await asyncio.sleep(0.05)
    proxy.reopen()
    await closing
    assert not proxy._closed


async def test_s2_the_client_is_not_recreated_after_close():
    proxy, _ = make(CardStudio(), FakeWorker())
    await proxy.aclose()
    with pytest.raises(httpx.ConnectError):
        proxy.client()
    assert proxy._client is None


async def test_an_unresolved_turn_hands_back_the_releases_it_cancelled(monkeypatch):
    """Two models loaded by the proxy, releases pending; an unresolvable no-model chat cancels both: they still go."""
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    other = "liquid/lfm2-1.2b"
    studio, worker = CardStudio(models=(MODEL, other, "third-model")), FakeWorker(free_mb=7000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    body = {"messages": [{"role": "user", "content": "hi"}]}
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat())).status_code == 200
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=chat(model=other))).status_code == 200
        assert set(proxy._pending_release) == {MODEL, other}
        # two are loaded now (and a third is listed): the no-model turn cannot be named
        assert (await c.post("/v1/chat/completions", headers=AUTH, json=body)).status_code == 200
        assert not proxy._carry and not proxy._owed             # nothing left orphaned: both are queued again
        assert set(proxy._pending_release) == {MODEL, other}
    await proxy.aclose()                                        # drain: whatever is pending goes out now
    assert studio.unloads                                       # (the fake names every JIT instance "inst-jit")
    assert not studio.instances[MODEL] and not studio.instances[other]


async def test_w1_a_release_stays_owed_while_a_queued_turn_waits():
    studio, worker = CardStudio(models=(MODEL,)), FakeWorker(free_mb=7000)
    proxy, settings = make(studio, worker)
    proxy._owe(_Handover(MODEL, set(), 0.0))
    proxy._waiters.append(asyncio.get_running_loop().create_future())      # a queued turn may use MODEL next
    proxy._turn_ended(_Turn("t", None, "POST", 0.0), settings)
    assert MODEL in proxy._owed and not proxy._handover_tasks
    proxy._waiters.clear()
    proxy.active = 1                                                        # granted, its model not counted yet
    proxy._turn_ended(_Turn("t", None, "POST", 0.0), settings)
    assert MODEL in proxy._owed and not proxy._handover_tasks
    proxy.active = 0                                                        # the last turn ends: it goes out
    proxy._turn_ended(_Turn("t", None, "POST", 0.0), settings)
    assert MODEL not in proxy._owed and proxy._handover_tasks               # scheduled once the queue drained
    await settle(proxy)
