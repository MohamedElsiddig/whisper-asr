"""MI S2 (#64o): GPU sharing and the worker's voice model (the LFM3-Audio `llama-server` child).

Owner Q1 = A: "never" only switches the idle timer off — when Whisper, the text model or LM Studio needs room an
idle model is still unloaded, never mid-sentence. So before a text task the idle voice model goes **first**, then
Whisper, then our LM Studio instances, then allowlisted ones; a speaking one is kept; Always frees it too; Off frees
nothing. Before a transcription the worker stops an idle voice model itself, so that room is counted and no LM
Studio model is evicted for nothing.

Fakes only: a scripted CUDA `/health` with a `tts` block and the `idle` block, and the fake LM Studio.
"""
import pytest

from test_gpu_share import W_LARGE, FakeCuda, FakeLm, build, snap
from test_gpu_share_speech import CHAT, CHAT_BYTES, LARGE, NEED_LARGE, lm_with_chat, prepare
from whisper_app.gpu_share import Need, TtsChild, build_snapshot, event_line, plan
from whisper_app.worker_client import WorkerTtsError

TTS_MB = 3300
VOICE = TtsChild("lfm3-audio-2b-q8", TTS_MB)
NEED_TEXT = Need("text", "qwen-4b", 3300)


def ids(p):
    return [(a.target, a.instance_id or a.model) for a in p.actions]


class CudaWithVoice(FakeCuda):
    """FakeCuda plus the voice model: `/health` `tts` (+ `idle.kinds.tts`) and `POST /tts/unload?if_idle=1`.
    `race` = the snapshot said idle but a sentence started before the stop arrived (the worker's 409)."""

    def __init__(self, *a, tts_loaded=True, speaking=False, race=False, registry=None, **kw):
        super().__init__(*a, **kw)
        self.tts_loaded, self.speaking, self.race = tts_loaded, speaking, race
        self.registry = registry
        self.tts_stops: list[bool] = []

    async def health(self, fresh: bool = False):
        h = await super().health(fresh)
        if self.registry is not None:              # the whole model registry, loaded or not (speech pre-flight)
            h["models"] = [{"id": m, "name": m, "present": True, "need_mb": mb, "last_load_ms": 2400}
                           for m, mb in self.registry.items()]
        h["tts"] = {"supported": True, "installed": True, "loaded": self.tts_loaded, "speaking": self.speaking,
                    "state": "ready", "vram_mb": TTS_MB}
        h["idle"] = {"version": 1, "saved": True, "kinds": {
            "tts": {"supported": True, "reason": None, "minutes": "never", "default": 30,
                    "loaded": self.tts_loaded, "busy": self.speaking,
                    "models": ["lfm3-audio-2b-q8"] if self.tts_loaded else [], "vram_mb": TTS_MB if self.tts_loaded
                    else None, "last_used_at": None, "idle_for_s": 0, "unloads_in_s": None}}}
        return h

    async def tts_unload(self, if_idle: bool = False):
        self.tts_stops.append(if_idle)
        if self.speaking or self.race:
            raise WorkerTtsError("speaking", 409, {"error": "speaking"})
        was, self.tts_loaded = self.tts_loaded, False
        return {"ok": True, "loaded": False, "was_loaded": was}


# ---------------------------------------------------------------- the pure plan
def test_smart_frees_the_idle_voice_model_before_whisper():
    s = snap(0, whisper=[W_LARGE])
    s.tts = VOICE
    p = plan(s, Need("text", "qwen-4b", 5000), "smart", now=100.0, min_resident_sec=0)
    assert ids(p) == [("tts", "lfm3-audio-2b-q8"), ("whisper", "large-v3")]
    assert p.outcome == "freed"
    # enough with the voice model alone: Whisper stays warm
    assert ids(plan(s, Need("text", "qwen-4b", 2500), "smart", now=100.0, min_resident_sec=0)) == \
        [("tts", "lfm3-audio-2b-q8")]


def test_a_speaking_voice_model_is_kept():
    s = snap(0)
    s.tts = TtsChild("lfm3-audio-2b-q8", TTS_MB, speaking=True)
    p = plan(s, NEED_TEXT, "smart", now=100.0, min_resident_sec=0)
    assert p.actions == [] and p.outcome == "kept:speaking"
    assert p.kept == [{"target": "tts", "model": "lfm3-audio-2b-q8", "who": "ours", "why": "speaking"}]
    assert ids(plan(s, NEED_TEXT, "always", now=100.0)) == []


def test_off_frees_nothing_and_always_frees_the_voice_model_even_when_it_fits():
    s = snap(9000, whisper=[W_LARGE])
    s.tts = VOICE
    assert plan(s, NEED_TEXT, "off", now=100.0).actions == []
    assert ids(plan(s, NEED_TEXT, "always", now=100.0)) == [("tts", "lfm3-audio-2b-q8"), ("whisper", "large-v3")]
    assert ids(plan(s, NEED_TEXT, "smart", now=100.0)) == []                # fits: Smart leaves both


def test_a_speech_task_never_plans_the_voice_model():
    """The worker stops an idle voice model itself before Whisper loads: the plan only frees LM Studio."""
    s = snap(0)
    s.tts = VOICE
    for policy in ("smart", "always"):
        assert all(a.target != "tts" for a in plan(s, Need("speech", LARGE, 3800), policy, now=100.0).actions)


def test_the_snapshot_reads_the_voice_model():
    def seen(kind, ident):
        return 0.0

    health = {"backend": "cuda", "mem_kind": "vram", "vram_free_mb": 1000, "loaded_models": [],
              "tts": {"loaded": True, "speaking": False, "vram_mb": 3000},
              "idle": {"kinds": {"tts": {"models": ["lfm3"], "vram_mb": 3100, "busy": True}}}}
    s = build_snapshot(health, None, now=1.0, ours=set(), in_flight=lambda k: 0, footprint=lambda k, c: None,
                       seen=seen)
    assert (s.tts.id, s.tts.mb, s.tts.speaking) == ("lfm3", 3100, True)     # the idle kind's busy = speaking
    health["tts"] = {"loaded": True, "speaking": True, "vram_mb": 3000}
    del health["idle"]                                                     # a worker before MI
    s = build_snapshot(health, None, now=1.0, ours=set(), in_flight=lambda k: 0, footprint=lambda k, c: None,
                       seen=seen)
    assert (s.tts.id, s.tts.mb, s.tts.speaking) == ("tts", 3000, True)
    health["tts"]["loaded"] = False
    assert build_snapshot(health, None, now=1.0, ours=set(), in_flight=lambda k: 0, footprint=lambda k, c: None,
                          seen=seen).tts is None


def test_the_event_line_names_the_voice_model():
    line = event_line({"outcome": "freed", "actions": [{"target": "tts", "model": "lfm3", "name": "voice model",
                                                        "ok": True, "gb_freed": 3.2, "unload_sec": 0.4}]})
    assert line == "freed the voice model · 3.2 GB · 0.4 s"
    assert event_line({"outcome": "kept:speaking", "actions": []}) == "kept: the voice model was speaking"


# ---------------------------------------------------------------- the service: a text task (#54)
async def test_smart_text_task_stops_the_idle_voice_model_first(tmp_path):
    worker = CudaWithVoice(free=(1000, 1000, 4800))
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    token = await tm.begin_run(tm.config(), task="clean-up")
    assert worker.tts_stops == [True]                                      # the never-waiting form
    ev = token["gpu"]
    assert [(a["model"], a["ok"]) for a in ev["actions"]] == [("lfm3-audio-2b-q8", True)]   # Whisper stays warm
    assert worker.unloads == []
    await tm.end_run(token)
    assert "freed the voice model" in share.events()[0]["line"]


async def test_always_stops_the_voice_model_before_a_text_task_even_when_it_fits(tmp_path):
    worker = CudaWithVoice(free=(9000,))
    share, tm, worker, lm, st = build(tmp_path, worker=worker, policy="always")
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.tts_stops == [True] and worker.unloads == ["large-v3"]


async def test_off_never_stops_the_voice_model(tmp_path):
    worker = CudaWithVoice(free=(0,))
    share, tm, worker, lm, st = build(tmp_path, worker=worker, policy="off")
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.tts_stops == [] and worker.unloads == [] and share.events() == []


async def test_a_speaking_voice_model_is_never_asked_to_stop(tmp_path):
    worker = CudaWithVoice(free=(0,), speaking=True, loaded=())
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    token = await tm.begin_run(tm.config())
    assert worker.tts_stops == []
    assert token["gpu"]["kept"] == [{"target": "tts", "model": "lfm3-audio-2b-q8", "who": "ours",
                                     "why": "speaking"}]
    assert token["gpu"]["outcome"] == "kept:speaking"
    await tm.end_run(token)


async def test_a_409_from_the_worker_maps_to_kept_speaking(tmp_path):
    """A sentence started between the snapshot and the stop: the worker refuses, the run goes on."""
    worker = CudaWithVoice(free=(0,), race=True, loaded=())
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    token = await tm.begin_run(tm.config())
    assert worker.tts_stops == [True]
    action = token["gpu"]["actions"][0]
    assert action["ok"] is False and action["kept"] == "speaking"
    assert token["gpu"]["outcome"] == "kept:speaking"
    assert ("load", "qwen-4b") in lm.calls                                  # the clean-up still runs
    await tm.end_run(token)


# ---------------------------------------------------------------- the service: a transcription (BUG-7)
@pytest.mark.parametrize("speaking", [False, True])
async def test_prepare_speech_counts_the_idle_voice_model(tmp_path, speaking):
    """1,600 MB free, large-v3 needs 3,844: the idle voice model's declared 3,300 MB less the 400 MB W7 margin (the worker stops it itself) is
    enough with the margin, so the chat model stays. While it speaks it is not room, and the chat model goes."""
    worker = CudaWithVoice(free=(1600, 6000), loaded=(), speaking=speaking, registry={LARGE: NEED_LARGE})
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    ev = await prepare(share)
    assert worker.tts_stops == []                                          # the worker does it, not the app
    if speaking:
        assert lm.unloads() == ["chat-1"] and ev["outcome"] == "freed"
    else:
        assert ev is None and lm.unloads() == [] and lm.calls == []


async def test_prepare_speech_with_policy_off_does_nothing(tmp_path):
    worker = CudaWithVoice(free=(0,), loaded=(), registry={LARGE: NEED_LARGE})
    share, tm, worker, lm, st = build(tmp_path, worker=worker, lm=FakeLm({CHAT: CHAT_BYTES},
                                                                         loaded={CHAT: ["chat-1"]}), policy="off")
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None
    assert lm.unloads() == [] and worker.tts_stops == []


# ---------------------------------------------------------------- a refused LM Studio load (BUG-2), MI review W3
def _failed_load_share(worker):
    from test_translate_laptop_bugs import _share
    return _share(worker)


async def _free_after_refusal(share):
    from test_translate_laptop_bugs import CFG
    return await share.free_whisper_after_failed_load(CFG, task="translate", reason="out of GPU memory")


@pytest.mark.parametrize("whisper,words", [
    (("large-v3",), "freed the voice model and Whisper to retry"),
    ((), "freed the voice model to retry"),
])
async def test_a_refused_load_names_what_was_really_freed(whisper, words):
    worker = CudaWithVoice(free=(900, 4800), loaded=whisper)
    share = _failed_load_share(worker)
    ev = await _free_after_refusal(share)
    assert ev is not None and ev["retry"] is True
    assert ev["reason"].endswith(words), ev["reason"]
    assert worker.tts_stops == [True] and worker.unloads == list(whisper)


async def test_a_refused_load_with_whisper_only_still_says_whisper():
    worker = CudaWithVoice(free=(900, 4800), loaded=("large-v3",), tts_loaded=False)
    ev = await _free_after_refusal(_failed_load_share(worker))
    assert ev["reason"].endswith("freed Whisper to retry") and worker.tts_stops == []


async def test_a_voice_model_that_was_already_gone_is_not_a_retry():
    """The snapshot saw it loaded, the worker had stopped it meanwhile (`was_loaded: false`): nothing came back,
    so no "freed" and no retry."""
    worker = CudaWithVoice(free=(900,), loaded=())

    async def stopped_already(if_idle=False):
        worker.tts_stops.append(if_idle)
        return {"ok": True, "loaded": False, "was_loaded": False}
    worker.tts_unload = stopped_already
    share = _failed_load_share(worker)
    assert await _free_after_refusal(share) is None
    ev = share.events()[0]
    assert worker.tts_stops == [True] and "freed" not in ev["reason"], ev["reason"]
    assert ev["reason"].endswith("no Whisper model to free")


async def test_a_whisper_unload_that_freed_nothing_is_not_a_retry():
    worker = CudaWithVoice(free=(900,), loaded=("large-v3",), tts_loaded=False)

    async def not_resident(model_id):
        worker.unloads.append(model_id)
        return {"ok": True, "unloaded": model_id, "was_loaded": False, "freed_mb": 0}
    worker.unload_model = not_resident
    share = _failed_load_share(worker)
    assert await _free_after_refusal(share) is None
    assert worker.unloads == ["large-v3"] and "freed" not in share.events()[0]["reason"]


async def test_a_speaking_voice_model_is_worded_as_kept():
    worker = CudaWithVoice(free=(900,), loaded=(), speaking=True)
    share = _failed_load_share(worker)
    assert await _free_after_refusal(share) is None
    assert share.events()[0]["reason"].endswith("the voice model was speaking, kept")
