"""BUG-7: the speech side of GPU sharing — a transcription frees an LM Studio chat model when the speech model
does not fit on the card.

Evidence this covers (laptop, 30 Oct): with LM Studio's `qwen3.8-4b` resident (5,442 MiB) and the worker's own
Whisper unloaded, `POST /v1/audio/transcriptions` (model=large-v3) → the worker answered 507 `need 3844, free
2192`, and the LM Studio model was never touched even with `gpu_share_may_unload: ["qwen3.8-4b"]`. Home
Assistant never unloads the chat model, so the app must.

Fakes only: a scripted CUDA `/health`, a fake LM Studio over `httpx.MockTransport`, and the fake native worker the
rest of the suite uses. No real model is loaded and nothing leaves the process.
"""
import logging
import time

import httpx
import pytest

from conftest import FakeWorker
from test_gpu_share import LM_URL, FakeLm, build
from whisper_app import gpu_share as gs
from whisper_app.gpu_share import MemorySnapshot, Need, Whisper, event_line, plan, speech_need
from whisper_app.worker_client import WorkerError

CHAT = "qwen-4b"                     # the model Home Assistant keeps resident
CHAT_BYTES = 2_500_000_000
CHAT_MB = gs.estimate_text_mb(CHAT_BYTES)      # 3134 MB resident (weights × 1.10 + the small KV tier)
LARGE = "large-v3"
TURBO = "large-v3-turbo"
NEED_LARGE = 3844                    # the worker's own `need_mb` for large-v3 (weights + the CUDA context)
FREE_WITH_CHAT, FREE_WITHOUT = 2192, 6800      # the laptop's own figures on an 8,188 MB card


# ---------------------------------------------------------------- fakes
class CudaWorker:
    """A CUDA worker's `/health`: its whole model registry with the worker's own `need_mb` for each (loaded or
    not — that is what makes a pre-flight decision possible), the resident ids, and a scripted free-VRAM series
    (the last value repeats, like a real reading that settles)."""

    def __init__(self, free=(FREE_WITH_CHAT,), loaded=(), registry=None, busy=False):
        self.free = list(free)
        self.loaded = list(loaded)
        self.registry = dict(registry or {LARGE: NEED_LARGE, TURBO: 2400})
        self.busy = busy
        self.unloads: list[str] = []
        self.health_calls = 0

    async def health(self):
        self.health_calls += 1
        free = self.free.pop(0) if len(self.free) > 1 else self.free[0]
        return {"backend": "cuda", "mem_kind": "vram", "vram_free_mb": free, "total_mem_bytes": 8188 << 20,
                "loaded_models": list(self.loaded), "busy": self.busy,
                "models": [{"id": mid, "name": mid, "present": True, "need_mb": mb, "last_load_ms": 2400}
                           for mid, mb in self.registry.items()]}

    async def unload_model(self, model_id):
        self.unloads.append(model_id)
        self.loaded.remove(model_id)
        return {"ok": True, "freed_mb": self.registry.get(model_id)}


class BrokenLm(FakeLm):
    """LM Studio whose model list cannot be read (the server is off): every call raises like a refused socket."""

    async def handler(self, request):
        self.calls.append(("list",))
        raise httpx.ConnectError("refused", request=request)


def lm_with_chat(**kw) -> FakeLm:
    """LM Studio with the chat model resident (one instance, not ours)."""
    return FakeLm({CHAT: CHAT_BYTES}, loaded={CHAT: ["chat-1"]}, **kw)


async def prepare(share, model=LARGE, **kw):
    return await share.prepare_speech(worker_id="w1", model_id=model, task="transcription", **kw)


def test_the_wildcard_expands_to_the_models_loaded_now():
    """`["*"]` becomes the model keys LM Studio has loaded in this snapshot — never the saved list, which stays
    `["*"]` (the API and the card show that)."""
    snap = MemorySnapshot("vram", 8188, 0, 1.0, [],
                          [gs.LmInstance(CHAT, "chat-1", CHAT_MB), gs.LmInstance("hermes-4b", "h-1", 3312)],
                          lm_rows=[])
    assert gs.expand_allow(["*"], snap) == [CHAT, "hermes-4b"]
    assert gs.expand_allow(["*", CHAT], snap) == [CHAT, "hermes-4b"]          # no "*" left, no duplicates
    assert gs.expand_allow([CHAT], snap) == [CHAT]                            # an exact key is untouched
    assert gs.expand_allow([], snap) == []
    assert gs.expand_allow(["*"], MemorySnapshot("vram", 8188, 0, 1.0, [], [], lm_rows=[])) == []


@pytest.mark.parametrize("chat", [CHAT, "hermes-4b"])
async def test_the_wildcard_frees_any_loaded_model(tmp_path, chat):
    """Owner (30 Oct): "i dont want to specify a model here … it should auto unload all" — `["*"]` may unload
    whatever LM Studio has loaded, whichever model it is."""
    lm = FakeLm({chat: CHAT_BYTES}, loaded={chat: [f"{chat}-1"]})
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT, FREE_WITHOUT)), lm=lm)
    st.data["gpu_share_may_unload"] = [gs.WILDCARD]
    ev = await prepare(share)
    assert lm.unloads() == [f"{chat}-1"]                        # by instance id, never by model name
    assert ev["outcome"] == "freed" and ev["actions"][0]["model"] == chat


async def test_the_wildcard_keeps_an_answering_instance(tmp_path):
    """The wildcard only widens "the owner allows this model": a request through this app is still never cut."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = ["*"]
    with share.in_flight(LM_URL, CHAT):
        ev = await prepare(share)
    assert lm.unloads() == [] and ev["outcome"] == "kept:answering"


async def test_the_wildcard_keeps_a_claimed_instance(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = ["*"]
    share.claim(share.domain_for("w1", LM_URL).key, "lm", CHAT)
    ev = await prepare(share)
    assert lm.unloads() == []
    assert ev["kept"] == [{"target": "lm", "model": CHAT, "who": "lmstudio", "why": "claimed"}]


async def test_the_wildcard_keeps_a_recently_loaded_instance(tmp_path):
    lm = FakeLm({CHAT: CHAT_BYTES})                            # nothing resident when the app first looks
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm,
                                      gpu_share_min_resident_sec=10)
    st.data["gpu_share_may_unload"] = ["*"]
    await share.snapshot(share.domain_for("w1", LM_URL))        # the domain has been read: a new instance is dated
    lm.loaded[CHAT] = ["chat-1"]                                # loaded a moment ago
    ev = await prepare(share)
    assert lm.unloads() == [] and ev["kept"][0]["why"] == "recent"


async def test_the_wildcard_with_nothing_loaded_makes_no_decision(tmp_path):
    """`["*"]` with nothing loaded is an empty list: no decision, no event — only the one list read to expand it."""
    lm = FakeLm({CHAT: CHAT_BYTES})
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm)
    st.data["gpu_share_may_unload"] = ["*"]
    ev = await prepare(share)                                  # BUG-11: a decision is always recorded
    assert ev is not None and ev["actions"] == [] and lm.unloads() == [] and len(share.events()) == 1


async def test_the_wildcard_is_named_once_in_the_log_never_a_list(tmp_path, caplog):
    """The log says "any model" once per domain instead of enumerating what the wildcard expanded to."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = ["*"]
    caplog.set_level(logging.INFO, logger="whisper_app.gpu_share")
    await prepare(share)                                       # frees the chat model, and notes the wildcard
    lm.loaded[CHAT] = ["chat-2"]                               # loaded again, and now answering
    with share.in_flight(LM_URL, CHAT):
        ev = await prepare(share)
    assert ev["outcome"] == "kept:answering"                   # a second decision on the same domain
    said = [r.getMessage() for r in caplog.records if "any model" in r.getMessage()]
    assert len(said) == 1
    assert CHAT not in said[0] and "chat-1" not in said[0]     # never the models it expanded to


async def test_an_explicit_key_never_frees_another_loaded_model(tmp_path):
    """The old behaviour is unchanged: listing one model frees that one and keeps the rest."""
    lm = FakeLm({CHAT: CHAT_BYTES, "hermes-4b": 1_000_000_000},
                loaded={CHAT: ["chat-1"], "hermes-4b": ["h-1"]})
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT, FREE_WITHOUT)), lm=lm)
    st.data["gpu_share_may_unload"] = [CHAT]
    ev = await prepare(share)
    assert lm.unloads() == ["chat-1"]
    assert ev["kept"] == [{"target": "lm", "model": "hermes-4b", "who": "lmstudio", "why": "not-allowed"}]


# ---------------------------------------------------------------- the pure decision
def test_the_speech_need_is_the_workers_own_number():
    health = {"mem_kind": "vram", "loaded_models": [],
              "models": [{"id": LARGE, "present": True, "need_mb": NEED_LARGE},
                         {"id": "big", "present": True, "size_bytes": 3_000_000_000}]}
    need = speech_need(health, LARGE)
    assert (need.kind, need.model, need.mb, need.resident) == ("speech", LARGE, NEED_LARGE, False)
    assert speech_need(health, "big").mb == gs.whisper_mb({"size_bytes": 3_000_000_000}, "vram")   # no need_mb
    assert speech_need(health, "absent") is None                        # an id the worker does not list
    assert speech_need(health, None) is None
    assert speech_need({"loaded_models": [LARGE]}, LARGE).resident is True
    assert speech_need(None, LARGE) is None                              # no /health at all: nothing decided


def test_a_not_installed_row_and_a_zero_need_are_read_correctly():
    """Review: a row that is not installed still publishes `need_mb` (weights 0 + the context) and would look like
    it fits; and Parakeet on the CPU provider publishes `need_mb: 0`, which is a real answer (no VRAM), not an
    unknown size."""
    absent = {"mem_kind": "vram", "loaded_models": [],
              "models": [{"id": LARGE, "present": False, "need_mb": 900}]}
    assert speech_need(absent, LARGE) is None                            # not installed: nothing to make room for
    cpu = {"mem_kind": "vram", "loaded_models": [],
           "models": [{"id": "parakeet-tdt-0.6b-v2", "present": True, "need_mb": 0}]}
    assert speech_need(cpu, "parakeet-tdt-0.6b-v2").mb == 0
    assert gs.whisper_mb({"need_mb": 0}, "vram") == 0
    assert gs.whisper_mb({"need_mb": None, "size_bytes": None}, "vram") is None


def test_the_workers_swap_counts_only_the_weights_it_really_returns():
    """Review W2: `need_mb` is weights + the worker's overhead, and that overhead (the CUDA context) is not
    returned to the card when the worker swaps a model out. Counting it made the borderline case believe it
    fitted and then 507 (the bug's own numbers: 8,188 − 5,442 = 2,746 expected, 2,192 measured)."""
    assert gs.whisper_weights_mb(2400, "vram") == 1500            # Turbo: 1,500 MB of weights + 900 MB context
    assert gs.whisper_weights_mb(NEED_LARGE, "vram") == NEED_LARGE - gs.WHISPER_OVERHEAD_MB["vram"]
    assert gs.whisper_weights_mb(2400, "unified") == 2400 - gs.WHISPER_OVERHEAD_MB["unified"]
    assert gs.whisper_weights_mb(None, "vram") == 0 and gs.whisper_weights_mb(500, "vram") == 0


def test_a_speech_task_frees_our_own_instance_but_a_foreign_one_only_when_allowlisted():
    """The plan's documented speech order: our own instance is ours to unload (we loaded it for a clean-up and
    unload it at the end of every run), a foreign model only when the owner allowlisted it. `prepare_speech`
    itself never starts a decision while the allowlist is empty."""
    ours = gs.LmInstance(CHAT, "ours-1", CHAT_MB, ours=True)
    foreign = gs.LmInstance("hermes-4b", "owner-1", 3312)
    snap = MemorySnapshot("vram", 8188, 0, 1.0, [], [foreign, ours], lm_rows=[])
    speech = Need("speech", LARGE, NEED_LARGE)
    p = plan(snap, speech, "smart", allow=(CHAT,), now=1.0, margin_mb=600)
    assert [a.instance_id for a in p.actions] == ["ours-1"]              # ours first, the foreign one is not allowed
    p = plan(snap, speech, "smart", allow=("hermes-4b",), now=1.0, margin_mb=600)
    assert [a.instance_id for a in p.actions] == ["ours-1", "owner-1"]


def test_the_workers_own_swap_counts_as_room():
    """BUG-7 regression guard: the worker releases its own Whisper when it loads another model, so the app must
    not evict Home Assistant's chat model for memory the worker frees itself — counting only the weights it really
    gives back (review W2)."""
    snap = MemorySnapshot("vram", 8188, 2650, 1.0, [Whisper(TURBO, 2400)], [gs.LmInstance(CHAT, "chat-1", 3312)],
                          lm_rows=[])
    room = gs.whisper_weights_mb(2400, "vram")                  # 1,500 MB: the CUDA context stays in the process
    # 2650 free alone is short of 3300 + 600, so without the swap the chat model is evicted…
    without = plan(snap, Need("speech", "medium", 3300), "smart", allow=(CHAT,), now=1.0, margin_mb=600)
    assert [a.instance_id for a in without.actions] == ["chat-1"]
    # …with the 1,500 MB the worker swaps out it fits (2650 + 1500 − 600 = 3550), so nothing is touched
    assert plan(snap, Need("speech", "medium", 3300), "smart", allow=(CHAT,), now=1.0, margin_mb=600,
                worker_frees_mb=room).actions == []
    # the Large-v3 the bug was about does not fit on that swap alone (3550 < 3844): the chat model must go
    assert [a.instance_id for a in plan(snap, Need("speech", LARGE, NEED_LARGE), "smart", allow=(CHAT,), now=1.0,
                                        margin_mb=600, worker_frees_mb=room).actions] == ["chat-1"]
    # a text task never counts it: there the plan frees Whisper itself
    assert plan(snap, Need("text", "other", 6000), "smart", now=1.0, margin_mb=600,
                worker_frees_mb=room).actions[0].model == TURBO


# ---------------------------------------------------------------- prepare_need: the TTS child (2026-10-30)
async def test_tts_need_frees_the_chat_model_the_answer_left_resident(tmp_path):
    """Owner's pipeline: voice → STT → answer → **spoken reply**. Right after the answer the chat model is still
    resident (the proxy keeps it 5 s), and LFM3 needs ~3.3 GB — the console showed "No room on the GPU"."""
    worker = CudaWorker(free=(FREE_WITH_CHAT, FREE_WITHOUT), loaded=())
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    ev = await share.prepare_need(worker_id="w1", need_mb=3300, model="tts:lfm3-audio-2b-q8", task="tts")
    assert lm.unloads() == ["chat-1"]                           # by instance id, never by model name
    assert ev["task"] == "tts" and ev["kind"] == "tts"
    assert ev["need"] == {"model": "tts:lfm3-audio-2b-q8", "mb": 3300, "resident": False}
    assert ev["outcome"] == "freed" and ev["fits"] is True


async def test_tts_need_makes_no_call_when_the_card_has_room(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(6000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await share.prepare_need(worker_id="w1", need_mb=3300, model="tts:x") is None
    assert lm.calls == [] and share.events() == []


async def test_tts_need_counts_the_whisper_the_worker_will_unload(tmp_path):
    """The worker now drops Whisper for the TTS child, so its **weights** count as room: 2400 + 1500 − 600 = 3300
    ≥ 3300, and the chat model is left alone."""
    worker = CudaWorker(free=(2400,), loaded=(TURBO,), registry={LARGE: NEED_LARGE, TURBO: 2400})
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await share.prepare_need(worker_id="w1", need_mb=3300, model="tts:x") is None
    assert lm.calls == [] and lm.unloads() == []


async def test_tts_need_does_nothing_without_a_size_or_an_allowlist(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await share.prepare_need(worker_id="w1", need_mb=None, model="tts:x") is None
    st.data["gpu_share_may_unload"] = []
    st.data["gpu_share_protected"] = [CHAT]                    # the owner keeps it: still nothing is freed
    ev = await share.prepare_need(worker_id="w1", need_mb=3300, model="tts:x")
    assert ev is not None and ev["actions"] == [] and lm.unloads() == []


def test_the_speech_event_line_says_the_model_could_not_load():
    assert event_line({"outcome": "didnt-fit", "kind": "speech", "actions": []}) == \
        "didn't fit — the speech model could not load"
    assert event_line({"outcome": "didnt-fit", "kind": "text", "actions": []}) == "didn't fit — ran partly on CPU"


# ---------------------------------------------------------------- prepare_speech, with the fakes
async def test_enough_free_vram_makes_no_lmstudio_call(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(6000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share, audio_s=12.0) is None
    assert lm.calls == [] and share.events() == []              # no list, no unload, no event
    assert worker.health_calls == 1                             # one /health read, nothing else


async def test_a_resident_speech_model_is_left_alone(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(200,), loaded=(LARGE,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None
    assert lm.calls == [] and share.events() == []


async def test_the_workers_own_swap_is_enough_so_the_chat_model_stays(tmp_path):
    """The coexistence case: a small chat model + a resident Turbo, a Large-v3 job the swap really covers
    (3400 + 1500 − 600 = 4300 ≥ 3844). The worker swaps its own Turbo out — the app must not evict the chat
    model for that."""
    worker = CudaWorker(free=(3400,), loaded=(TURBO,), registry={LARGE: NEED_LARGE, TURBO: 2400})
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None
    assert lm.calls == [] and share.events() == []


async def test_the_borderline_case_frees_the_chat_model(tmp_path):
    """Review W2's exact case: chat model resident, Turbo resident, ~2,400 MB free, Large-v3 needed. The swap
    returns 1,500 MB of weights, not Turbo's 2,400 MB `need_mb`: 2,400 + 1,500 − 600 = 3,300 < 3,844, so the chat
    model must be freed — counting `need_mb` said 4,200, believed it fitted and the worker answered 507."""
    worker = CudaWorker(free=(2400, FREE_WITHOUT), loaded=(TURBO,), registry={LARGE: NEED_LARGE, TURBO: 2400})
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    ev = await prepare(share)
    assert lm.unloads() == ["chat-1"]
    assert ev["outcome"] == "freed" and ev["fits"] is True
    assert ev["free_before_mb"] == 2400 and ev["free_after_mb"] == FREE_WITHOUT


async def test_not_enough_frees_the_allowlisted_chat_model_by_instance_id(tmp_path):
    worker = CudaWorker(free=(FREE_WITH_CHAT, FREE_WITHOUT), loaded=())
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    ev = await prepare(share, audio_s=41.0)
    assert lm.unloads() == ["chat-1"]                           # by instance id, never by model name
    assert worker.unloads == []                                 # never our own Whisper
    assert ev["task"] == "transcription" and ev["kind"] == "speech"
    assert ev["outcome"] == "freed" and ev["fits"] is True
    assert ev["need"] == {"model": LARGE, "mb": NEED_LARGE, "resident": False}
    assert ev["free_before_mb"] == FREE_WITH_CHAT and ev["free_after_mb"] == FREE_WITHOUT
    action = ev["actions"][0]
    assert (action["target"], action["model"], action["who"], action["ok"]) == ("lm", CHAT, "lmstudio", True)
    assert action["gb_freed"] == round(CHAT_MB / 1024, 1)
    assert ev["line"].startswith(f"freed {CHAT}") and "GB" in ev["line"]
    assert share.events()[0] is ev                              # the Connections card's recent decisions


async def test_a_protected_model_is_never_freed_and_the_decision_is_recorded(tmp_path):
    """Q5: any idle model may go except the protected ones (an empty list is the new default rule)."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_protected"] = [CHAT]
    ev = await prepare(share)
    assert ev is not None and ev["outcome"] == "kept:protected" and lm.unloads() == []
    assert share.events()[0] is ev


async def test_the_policy_off_touches_nothing(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat(),
                                      policy="off")
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None
    assert lm.calls == [] and worker.health_calls == 0 and share.events() == []


async def test_worker_none_touches_nothing(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    st.data["gpu_share_worker"] = "none"
    assert await prepare(share) is None
    assert lm.calls == [] and worker.health_calls == 0


async def test_an_lmstudio_on_another_machine_touches_nothing(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat(),
                                      text_model_base_urls={"lmstudio": "http://192.168.1.50:1234/v1"})
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None
    assert lm.calls == [] and worker.health_calls == 0


async def test_a_model_that_is_answering_is_never_unloaded(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    with share.in_flight(LM_URL, CHAT):
        ev = await prepare(share)
    assert lm.unloads() == []
    assert ev["outcome"] == "kept:answering" and ev["line"] == "kept: LM Studio was answering"


async def test_a_claimed_model_is_never_unloaded(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    domain = share.domain_for("w1", LM_URL)
    share.claim(domain.key, "lm", CHAT)
    ev = await prepare(share)
    assert lm.unloads() == [] and ev["outcome"] == "didnt-fit"
    assert ev["kept"] == [{"target": "lm", "model": CHAT, "who": "lmstudio", "why": "claimed"}]


async def test_a_recently_loaded_model_is_kept_by_smart(tmp_path):
    lm = FakeLm({CHAT: CHAT_BYTES})                            # nothing resident when the app first looks
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm,
                                      gpu_share_min_resident_sec=10)
    st.data["gpu_share_may_unload"] = [CHAT]
    await share.snapshot(share.domain_for("w1", LM_URL))        # the domain has been read: a new instance is dated
    lm.loaded[CHAT] = ["chat-1"]                                # Home Assistant loaded it a moment ago
    ev = await prepare(share)
    assert lm.unloads() == [] and ev["outcome"] == "didnt-fit"
    assert ev["kept"][0]["why"] == "recent"


async def test_an_lmstudio_that_does_not_answer_does_nothing_and_logs_once(tmp_path, caplog):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)),
                                      lm=BrokenLm(models={CHAT: CHAT_BYTES}))
    st.data["gpu_share_may_unload"] = [CHAT]
    caplog.set_level(logging.WARNING, logger="whisper_app.gpu_share")
    assert await prepare(share) is None
    assert await prepare(share) is None
    assert share.events() == [] and lm.calls == [("list",), ("list",)]
    said = [r for r in caplog.records if "did not answer its model list" in r.getMessage()]
    assert len(said) == 1                                       # logged once, never on every job


async def test_a_broken_decision_never_raises(tmp_path, caplog):
    """A GPU-sharing decision is an improvement: an unexpected failure is logged and the transcription goes on."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    share._lm_base_url = lambda: 1 / 0                           # noqa: SLF001 - a decision that blows up
    caplog.set_level(logging.WARNING, logger="whisper_app.gpu_share")
    assert await prepare(share) is None
    assert any("could not make room" in r.getMessage() for r in caplog.records)


async def test_a_held_domain_lock_means_no_decision_and_no_delay(tmp_path, monkeypatch):
    """Review W1: `prepare_text` holds the domain lock across LM Studio's load (LOAD_TIMEOUT, 180 s). A job or a
    Live session must never wait on a clean-up — a held lock is "no decision", bounded by SPEECH_LOCK_TIMEOUT_SEC."""
    worker = CudaWorker(free=(FREE_WITH_CHAT, FREE_WITHOUT))
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    domain = share.domain_for("w1", LM_URL)
    assert 0 < gs.SPEECH_LOCK_TIMEOUT_SEC <= 3.0                 # the shipped bound: seconds, never the 180 s load
    monkeypatch.setattr(gs, "SPEECH_LOCK_TIMEOUT_SEC", 0.05)
    lock = share._lock(domain.key)                               # noqa: SLF001 - the clean-up holds this
    async with lock:
        t = time.monotonic()
        assert await prepare(share) is None
        waited = time.monotonic() - t
    assert waited < 1.0                                          # bounded: it did not wait for the load
    assert lm.calls == [] and worker.health_calls == 0 and share.events() == []
    # and the lock was not taken from the clean-up: it is still held by us, then free again
    assert not lock.locked()


# ---------------------------------------------------------------- the paths that call it
class ChatAwareWorker(FakeWorker):
    """The built-in (native) worker, but its free memory and its `transcribe` follow LM Studio: 2192 MB free and
    the worker's own 507 while a chat model is resident (it cannot free another process's model), 6800 MB and a
    normal transcription once it is gone."""

    def __init__(self, lm):
        super().__init__()
        self.lm = lm
        self.transcribes = 0

    def _chat_resident(self) -> bool:
        return any(self.lm.loaded.values())

    async def _health(self):
        h = await super()._health()
        free = FREE_WITH_CHAT if self._chat_resident() else FREE_WITHOUT
        h.update({"backend": "cuda", "mem_kind": "vram", "vram_free_mb": free, "loaded_models": [],
                  "models": [{"id": "mlx-community/whisper-large-v3-mlx", "name": "large-v3", "present": True,
                              "need_mb": NEED_LARGE, "last_load_ms": 2600},
                             {"id": "mlx-community/whisper-large-v3-turbo", "name": "large-v3-turbo",
                              "present": True, "need_mb": 2400, "last_load_ms": 1800}]})
        return h

    async def transcribe(self, *a, **kw):
        self.transcribes += 1
        if self._chat_resident():
            raise WorkerError("not enough GPU memory to load large-v3: need 3844 MB, 2192 MB free")
        return await super().transcribe(*a, **kw)


async def test_the_transcription_path_frees_the_chat_model_before_the_worker_loads(make_harness, wav):
    """The owner's acceptance path: `POST /v1/audio/transcriptions` with a chat model resident must unload it by
    instance id (only because it is on `gpu_share_may_unload`), then transcribe — 200, no manual step."""
    lm = lm_with_chat()
    worker = ChatAwareWorker(lm)
    h = await make_harness(worker=worker, text_transport=httpx.MockTransport(lm.handler))
    h.svc.db.set_setting("gpu_share_may_unload", [CHAT])
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("take.wav", f, "audio/wav")},
                                data={"model": "large-v3"})
    assert r.status_code == 200, r.text
    assert r.json()["text"]
    assert lm.unloads() == ["chat-1"]
    assert worker.transcribes == 1
    ev = h.svc.gpu_share.events()[0]
    assert (ev["task"], ev["kind"], ev["outcome"]) == ("transcription", "speech", "freed")
    assert ev["actions"][0]["model"] == CHAT


async def test_the_transcription_path_fails_like_today_when_the_model_is_protected(make_harness, wav):
    lm = lm_with_chat()
    worker = ChatAwareWorker(lm)
    h = await make_harness(worker=worker, text_transport=httpx.MockTransport(lm.handler))
    h.svc.gpu_share.update({"protected": [CHAT]})
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("take.wav", f, "audio/wav")},
                                data={"model": "large-v3"})
    assert r.status_code == 500 and "not enough GPU memory" in r.json()["error"]["message"]
    assert ("unload",) not in [c[:1] for c in lm.calls] and lm.unloads() == []


async def test_a_failing_speech_decision_never_fails_the_job(make_harness, wav, caplog):
    """A GPU-sharing decision is an improvement, never a reason to fail a transcription: the runner guards its
    call site as well as the method's own try/except, so a `prepare_speech` that raises still ends 200."""
    h = await make_harness()

    class Exploding:
        async def prepare_speech(self, **kw):
            raise RuntimeError("the decision exploded")

    h.svc.runner.gpu_share = Exploding()
    caplog.set_level(logging.WARNING, logger="whisper_app.runner")
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("take.wav", f, "audio/wav")},
                                data={"model": "large-v3"})
    assert r.status_code == 200, r.text
    assert r.json()["text"]
    assert any("speech-side decision failed" in rec.getMessage() for rec in caplog.records)


async def test_a_live_session_asks_the_real_speech_side_once_per_worker(make_harness):
    """Live is a separate transcription path: opening a session makes the **real** decision before its first window
    loads the model — once, because the second session on that worker finds it warm (and the chat model already
    freed). A spy wraps the real method; it is not replaced."""
    lm = lm_with_chat()
    h = await make_harness(worker=ChatAwareWorker(lm), text_transport=httpx.MockTransport(lm.handler))
    h.svc.db.set_setting("gpu_share_may_unload", [CHAT])
    worker_id = h.svc.workers.default()["id"]
    calls = []
    real = h.svc.gpu_share.prepare_speech

    async def spy(**kw):
        calls.append(kw)
        return await real(**kw)

    h.svc.gpu_share.prepare_speech = spy
    for _ in range(2):
        r = await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": ""})
        assert r.status_code == 201, r.text
    assert calls == [{"worker_id": worker_id, "model_id": "mlx-community/whisper-large-v3-turbo", "task": "live"}]
    assert lm.unloads() == ["chat-1"]                           # the real decision ran: the chat model was freed
    ev = h.svc.gpu_share.events()[0]
    assert (ev["task"], ev["kind"], ev["outcome"]) == ("live", "speech", "freed")
    assert ev["need"]["model"] == "mlx-community/whisper-large-v3-turbo"


def test_the_text_path_is_unchanged_by_the_speech_side():
    """The clean-up decision is byte-identical: the same table case still frees our Whisper and then our instance,
    and no `worker_frees_mb` is ever counted for it."""
    ours = gs.LmInstance(CHAT, "ours-1", CHAT_MB, ours=True)
    snap = MemorySnapshot("vram", 8188, 0, 1.0, [Whisper(TURBO, 2400)], [ours], lm_rows=[])
    p = plan(snap, Need("text", "other", 4000), "smart", now=1.0, margin_mb=600)
    assert [(a.target, a.instance_id or a.model) for a in p.actions] == [("whisper", TURBO), ("lm", "ours-1")]
    assert p.outcome == "freed" and p.fits is True


async def test_nothing_is_decided_for_a_model_the_worker_does_not_size(tmp_path):
    """A plain OpenAI-compatible worker publishes no `need_mb` for an id: the speech side decides nothing (and
    never guesses), so a transcription behaves exactly as before."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(FREE_WITH_CHAT,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share, model="some-other-engine") is None
    assert lm.calls == [] and share.events() == []
