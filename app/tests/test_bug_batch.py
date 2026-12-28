"""Bug batch (31 Oct): BUG-10 Auto language (vote, fallback, no lock-in, retry with a language), BUG-11 (507 retry and
requeue, empty-list / proxy-loaded freeing, protected rule) and BUG-8 review items. Fakes only."""
import array
import math
import struct
import wave

import pytest

from whisper_app import gpu_share as gs
from whisper_app.chunking import speech_windows
from whisper_app.gpu_share import GpuShare, LmInstance, MemorySnapshot, Need, plan
from whisper_app.runner import JobRunner
from whisper_app.worker_client import WorkerError, WorkerVramInsufficient

# ---------------------------------------------------------------- BUG-10: pure vote
def test_vote_picks_arabic_from_the_owners_case():
    votes = {"ar": 0.28, "en": 0.05}                     # id .31 was the top language; ar/en only count
    assert JobRunner.decide_language(votes, 1) == "ar"


def test_vote_unsure_when_close_or_without_evidence():
    assert JobRunner.decide_language({"ar": 0.10, "en": 0.08}, 1) is None
    assert JobRunner.decide_language({"ar": 0.01, "en": 0.0}, 1) is None
    assert JobRunner.decide_language({"ar": 0, "en": 0}, 0) is None


def test_window_votes_restrict_to_ar_en_and_keep_the_old_confidence_rule():
    v = JobRunner._window_votes
    assert v({"language": "de", "probability": 0.9, "probs": {"de": 0.9, "ar": 0.03, "en": 0.01}}) == {"ar": 0.03, "en": 0.01}
    assert v({"language": "id", "probability": 0.98}) == {}
    assert v({"language": "ar", "probability": 0.3}) == {}
    assert v({"language": "ar", "probability": None}) == {"ar": 0.6}


# ---------------------------------------------------------------- BUG-10: windows over the recording
def _pcm(path, segments, total_s):
    a = array.array("f", [0.0]) * (total_s * 16000)
    for s0, s1 in segments:
        for i in range(s0 * 16000, s1 * 16000):
            a[i] = 0.3 * math.sin(i / 20)
    path.write_bytes(a.tobytes())


def test_speech_windows_spread_over_a_long_file(tmp_path):
    p = tmp_path / "x.f32"
    _pcm(p, [(2, 12), (100, 130), (230, 260)], 300)
    wins = speech_windows(str(p))
    starts = [w[0] / 16000 for w in wins]
    assert len(wins) == 3 and starts == sorted(starts) and starts[0] < 3 and 95 < starts[1] < 101 and 225 < starts[2] < 232


def test_short_file_gets_one_window(tmp_path):
    p = tmp_path / "s.f32"
    _pcm(p, [(1, 5)], 8)
    assert len(speech_windows(str(p))) == 1


# ---------------------------------------------------------------- BUG-10: the runner
async def test_default_language_is_used_when_unsure(h, wav):
    await h.client.put("/api/settings", json={"default_language": "en"})
    h.worker.detect_probs = {"id": 0.31, "ar": 0.05, "en": 0.04}
    job = await h.upload(wav, language="auto")
    done = await h.wait_status(job["id"])
    assert h.worker.calls[0]["language"] == "en" and done["language"] == "en"


async def test_unsure_with_auto_default_does_not_lock_the_first_chunks_guess_but_stays_ar_en(h, wav):
    h.worker.detect_prob = 0.3
    h.worker.detect_probs = None
    done = await h.wait_status((await h.upload(wav, language="auto"))["id"])
    assert done["status"] == "done" and done["language_confidence"] == "unsure"
    assert h.worker.calls and all(c["language"] in ("ar", "en") for c in h.worker.calls)     # never None, never id/de


async def test_unsure_auto_per_chunk_uses_the_workers_probabilities_and_never_lets_id_through(h, wav):
    """W6: the owner's case (id .31 on top) with Settings Auto: every chunk goes out as the better of ar/en."""
    h.worker.detect_probs = {"id": 0.31, "ar": 0.05, "en": 0.04}
    done = await h.wait_status((await h.upload(wav, language="auto"))["id"])
    assert done["status"] == "done" and done["language_confidence"] == "unsure"
    assert {c["language"] for c in h.worker.calls} == {"ar"}


async def test_a_sure_detection_has_no_unsure_flag(h, wav):
    done = await h.wait_status((await h.upload(wav, language="auto"))["id"])
    assert done["language"] == "ar" and done["language_confidence"] is None


async def test_a_507_at_detect_requeues_and_never_sets_language_source(h, wav, monkeypatch):
    h.svc.runner.retry_sec = 0.01
    h.worker.detect_507 = 1_000                              # every detect fails
    job = await h.upload(wav, language="auto")
    import asyncio
    await asyncio.sleep(0.6)
    row = h.svc.store.row(job["id"])
    assert row["status"] in ("queued", "running") and row["language_source"] is None
    assert "Not enough GPU memory" in (row["error"] or "") or row["status"] == "running"


async def test_a_507_is_retried_once_after_freeing_then_runs(h, wav):
    h.worker.transcribe_507 = 1                              # the first transcribe call 507s, the retry works
    done = await h.wait_status((await h.upload(wav, language="ar"))["id"])
    assert done["status"] == "done" and len(h.worker.calls) >= 1


async def test_a_persistent_507_fails_with_a_gpu_note_after_the_window(h, wav, monkeypatch):
    monkeypatch.setattr("whisper_app.runner.VRAM_REQUEUE_MAX_SEC", 0.0)
    h.worker.transcribe_507 = 10_000
    done = await h.wait_status((await h.upload(wav, language="ar"))["id"])
    assert done["status"] == "failed" and "Not enough GPU memory" in done["error"] and "3844" in done["error"]


# ---------------------------------------------------------------- BUG-10: retry with a language
async def test_retry_with_language(h, wav):
    first = await h.wait_status((await h.upload(wav, language="auto"))["id"])
    r = await h.client.post(f"/api/jobs/{first['id']}/retry", json={"language": "en"})
    assert r.status_code == 201 and r.json()["language_req"] == "en"
    r = await h.client.post(f"/api/jobs/{first['id']}/retry")
    assert r.status_code == 201 and r.json()["language_req"] == "auto"
    assert (await h.client.post(f"/api/jobs/{first['id']}/retry", json={"language": "id"})).status_code == 422


# ---------------------------------------------------------------- BUG-11 / Q5: the plan
def _snap(lm, free=0):
    return MemorySnapshot("vram", 8188, free, 100.0, [], list(lm), lm_rows=[])


NEED = Need("speech", "large-v3", 3900)


def test_idle_rule_frees_a_foreign_model_unless_protected():
    owner = LmInstance("hermes-4b", "i-o", 3400)
    free = plan(_snap([owner]), NEED, "smart", idle_rule=True, now=1000.0, min_resident_sec=0)
    assert [a.instance_id for a in free.actions] == ["i-o"]
    kept = plan(_snap([owner]), NEED, "smart", idle_rule=True, protected={"hermes-4b"}, now=1000.0,
                min_resident_sec=0)
    assert kept.actions == [] and kept.outcome == "kept:protected"


def test_idle_rule_never_frees_a_model_mid_answer_or_recent():
    busy = LmInstance("m", "i", 4000, in_flight=1)
    assert plan(_snap([busy]), NEED, "smart", idle_rule=True, now=1000.0).actions == []
    recent = LmInstance("m", "i", 4000, loaded_at=995.0)
    assert plan(_snap([recent]), NEED, "smart", idle_rule=True, now=1000.0, min_resident_sec=10).actions == []


def test_ours_are_freed_with_no_allow_list_but_protected_always_wins():
    ours = LmInstance("m", "i", 4000, ours=True)
    p = plan(_snap([ours]), NEED, "smart", allow=(), now=1000.0, min_resident_sec=0)
    assert [a.instance_id for a in p.actions] == ["i"]
    kept = plan(_snap([ours]), NEED, "smart", allow=(), protected={"m"}, now=1000.0, min_resident_sec=0)
    assert kept.actions == [] and kept.outcome == "kept:protected"


# ---------------------------------------------------------------- settings migration + proxy loads
def _gs(store):
    return GpuShare(read_setting=lambda k, d=None: store.get(k, d), write_setting=store.__setitem__,
                    workers=None, pool=None)


def test_migration_of_the_old_list():
    assert _gs({}).rule() == "idle"
    assert _gs({"gpu_share_may_unload": ["*"]}).rule() == "idle"
    s = {"gpu_share_may_unload": ["hermes-4b"]}
    assert _gs(s).rule() == "allow_list" and _gs(s)._allowance(None)[2] is False
    g = _gs(s)
    g.update({"may_unload": ["*"]})
    assert g.rule() == "idle" and g.settings()["protected"] == []
    g.update({"protected": ["a"], "rule": "idle"})
    assert g.settings()["protected"] == ["a"]
    with pytest.raises(gs.GpuShareError):
        g.update({"rule": "nope"})
    with pytest.raises(gs.GpuShareError):
        g.update({"protected": ["*"]})


def test_proxy_loaded_instances_are_ours():
    g = _gs({})
    g.note_proxy_load("qwen", {"old"})
    rows = [{"key": "qwen", "loaded_instances": [{"id": "old"}, {"id": "new"}]}]
    assert g._ours_for(rows) == {"new"}
    g.note_proxy_release("qwen")
    assert g._ours_for(rows) == set()


def test_constants_pinned_for_the_proxy_import():
    from whisper_app import lm_proxy
    assert lm_proxy.MARGIN_DEFAULT_MB == gs.MARGIN_DEFAULT_MB == 600
    assert gs.estimate_text_mb(5_000_000_000) == int(5_000_000_000 / 2**20 * 1.10) + 512
    assert lm_proxy.estimate_text_mb is gs.estimate_text_mb


def test_grace_env_parse_is_safe(monkeypatch):
    from whisper_app.lm_proxy import _grace_from_env
    monkeypatch.setenv("LM_PROXY_RELEASE_GRACE_SEC", "junk")
    assert _grace_from_env() == 5.0
    monkeypatch.setenv("LM_PROXY_RELEASE_GRACE_SEC", "nan")
    assert _grace_from_env() == 5.0
    monkeypatch.setenv("LM_PROXY_RELEASE_GRACE_SEC", "2")
    assert _grace_from_env() == 2.0


# ---------------------------------------------------------------- client
def test_vram_insufficient_note():
    e = WorkerVramInsufficient("x", 3844, 3689, [{"name": "qwen", "mb": 3000}])
    note = JobRunner.gpu_note(e, "large-v3")
    assert "3844" in note and "3689" in note and "qwen (3000 MB)" in note and "http" not in note


# ---------------------------------------------------------------- BUG-12: the worker choices
async def test_builtin_is_not_applicable_on_linux_and_never_offered(h):
    h.svc.pool.platform_fn = lambda: "linux"
    rows = (await h.client.get("/api/workers")).json()["workers"]
    builtin = next(w for w in rows if w["builtin"])
    assert builtin["available"] is False and builtin["reason"] == "not_this_platform"
    assert all(w["available"] for w in rows if not w["builtin"])
    state = (await h.client.get("/api/gpu-share")).json()
    assert all(o["id"] != builtin["id"] for o in state["worker_options"])
    r = await h.client.put("/api/gpu-share", json={"worker": builtin["id"]})
    assert r.status_code == 422


async def test_mac_behaviour_is_unchanged(h):
    h.svc.pool.platform_fn = lambda: "darwin"
    rows = (await h.client.get("/api/workers")).json()["workers"]
    builtin = next(w for w in rows if w["builtin"])
    assert builtin["available"] is True and builtin["reason"] is None
    opts = (await h.client.get("/api/gpu-share")).json()["worker_options"]
    assert [o["id"] for o in opts] == [builtin["id"]]              # the fake worker answers: ready


async def test_an_offline_worker_is_not_offered(h):
    h.svc.pool.platform_fn = lambda: "darwin"
    h.worker.online = False
    h.svc.pool.forget_probe(next(w for w in (await h.client.get("/api/workers")).json()["workers"] if w["builtin"])["id"])
    assert (await h.client.get("/api/gpu-share")).json()["worker_options"] == []


# ---------------------------------------------------------------- review W2 / W1 / QA S2 / W9
async def test_a_507_requeue_holds_no_worker_slot_and_cancel_works_at_once(h, wav):
    """W2: the back-off is a `not_before` the tick honours, never a sleep inside the slot."""
    import asyncio
    h.svc.runner.retry_sec = 30
    h.worker.transcribe_507 = 10_000
    job = await h.upload(wav, language="ar")
    runner = h.svc.runner
    for _ in range(300):
        row = h.svc.store.row(job["id"])
        if row["status"] == "queued" and job["id"] in runner._not_before and not runner.active:
            break
        await asyncio.sleep(0.02)
    row = h.svc.store.row(job["id"])
    assert row["status"] == "queued" and not runner.active and runner._not_before[job["id"]] > 0
    assert "Not enough GPU memory" in row["error"]
    r = await h.client.post(f"/api/jobs/{job['id']}/cancel")
    assert r.json()["status"] == "cancelled" and job["id"] not in runner._not_before


async def test_progress_resets_the_507_wait(h, wav, monkeypatch):
    """W1: a finished detection and every finished chunk forget the 507 timer, so only a stuck job times out."""
    runner = h.svc.runner
    forgot = []
    orig = runner._forget_vram
    monkeypatch.setattr(runner, "_forget_vram", lambda jid: (forgot.append(jid), orig(jid)))
    done = await h.wait_status((await h.upload(wav, language="auto"))["id"])
    assert done["status"] == "done" and len(forgot) >= 3          # detect, >= 1 chunk, completion


async def test_the_gpu_note_names_the_jobs_real_model(h, wav, monkeypatch):
    """QA S2: the note names the job's own model, not the default Turbo."""
    h.worker.ar_listed = True
    h.worker.installed.add("large-v3-turbo-ar")
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])  # a probe cached before ar_listed hides turbo-ar
    monkeypatch.setattr("whisper_app.runner.VRAM_REQUEUE_MAX_SEC", 0.0)
    h.worker.transcribe_507 = 10_000
    done = await h.wait_status((await h.upload(wav, language="ar", model="turbo-ar"))["id"])
    assert done["status"] == "failed" and "for Whisper Turbo · Arabic dialects:" in done["error"]


async def test_the_507_body_reaches_worker_vram_insufficient():
    """W9: the CUDA worker's 507 body (need, free, holders) survives the HTTP client."""
    import httpx
    from whisper_app.worker_client import OpenAICompatWorker
    body = {"error": "vram_insufficient", "need_mb": 3900, "free_mb": 35,
            "holders": [{"name": "qwen", "mb": 3000}]}
    client = OpenAICompatWorker("http://w.test", None, None)
    r = httpx.Response(507, json=body, request=httpx.Request("POST", "http://w.test/x"))
    e = client._vram_error(r, "vram_insufficient", "large-v3")
    assert isinstance(e, WorkerVramInsufficient) and (e.need_mb, e.free_mb) == (3900, 35)
    assert e.holders == body["holders"] and "need 3900 MB, 35 MB free" in str(e)


# ---------------------------------------------------------------- final fixes (1 Nov)
def test_native_detect_top_is_mapped_to_probs():
    """W3: the Mac worker's /detect answers `top: [{language, probability}]`, not `probs`."""
    from whisper_app.worker_client import native_detect_probs
    det = native_detect_probs({"language": "id", "probability": 0.4,
                               "top": [{"language": "id", "probability": 0.4}, {"language": "ar", "probability": 0.3}]})
    assert det["probs"] == {"id": 0.4, "ar": 0.3}
    assert JobRunner._window_lean(det)["ar"] == 0.3 and JobRunner._window_votes(det)["ar"] == 0.3
    from whisper_app.live import LiveManager
    assert LiveManager._ar_en(det) == ("ar", 0.3)
    assert native_detect_probs({"language": "ar", "probs": {"ar": 0.9}})["probs"] == {"ar": 0.9}   # CUDA shape kept
    assert native_detect_probs({"language": "en"}) == {"language": "en"}


async def test_native_client_detect_maps_top(monkeypatch):
    from whisper_app.worker_client import WorkerClient

    class C(WorkerClient):
        def __init__(self): pass
        async def _request(self, *a, **k):
            return {"language": "id", "probability": 0.4, "top": [{"language": "ar", "probability": 0.35}]}
    import tempfile, os
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(b"\0" * 64)
    try:
        det = await C().detect(f.name, 0, 64)
    finally:
        os.unlink(f.name)
    assert det["probs"] == {"ar": 0.35}


async def test_unsure_chunk_detects_once_per_window_and_the_job_language_follows_the_chunks(h, wav):
    """W5 + QA: one detect per chunk window (not per island), and Job.language = what was transcribed."""
    h.worker.detect_prob = 0.3
    h.worker.detect_probs = {"id": 0.31, "ar": 0.06, "en": 0.04}
    job = await h.upload(wav, language="auto")
    done = await h.wait_status(job["id"])
    assert done["status"] == "done" and done["language_confidence"] == "unsure"
    assert done["language"] == "ar" and {c["language"] for c in h.worker.calls} == {"ar"}
    windows = len(h.worker.detect_calls)
    assert windows == 1 + len(h.worker.calls)          # the job vote (one short window) + one per chunk, no more


@pytest.mark.parametrize("source, expect", [("api", "fr"), ("upload", "ar")])
async def test_auto_is_restricted_to_ar_en_for_console_jobs_only(h, wav, source, expect):
    """Scope: console jobs stay ar/en; /v1 (source "api") detects any language."""
    h.worker.detect_prob = 0.9
    h.worker.detect_probs = {"fr": 0.9, "ar": 0.04, "en": 0.01}
    h.worker.detected = "fr"
    if source == "upload":
        job = await h.upload(wav, language="auto")
    else:
        job = await h.svc.ingest_path(str(wav), language="auto", prompt="", source="api", vocabulary=False)
    done = await h.wait_status(job["id"])
    assert done["status"] == "done" and done["language"] == expect


# ---------------------------------------------------------------- BUG-11 step 3: a 507 frees what GPU sharing allows
# The worker said no with its own numbers (need 3844 MB, 3689 MB free = 155 short). `prepare_speech(short_by=...)`
# decides from those, with no swap credit, and always frees at least one idle eligible LM Studio instance.
import asyncio  # noqa: E402
import logging  # noqa: E402

import httpx  # noqa: E402
import numpy as np  # noqa: E402

from test_gpu_share import LM_URL, build  # noqa: E402
from test_gpu_share_speech import (CHAT, FREE_WITH_CHAT, LARGE, NEED_LARGE, TURBO, ChatAwareWorker,  # noqa: E402
                                   CudaWorker, lm_with_chat, prepare)
from whisper_app.utterance import EngineError, EngineRequest  # noqa: E402

SHORT = (NEED_LARGE, NEED_LARGE - 155)            # what the worker's 507 carries: need 3844, free 3689


class FreshWorker(CudaWorker):
    """A CUDA worker that records how `/health` was asked."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.fresh_args: list[bool] = []

    async def health(self, fresh: bool = False):
        self.fresh_args.append(fresh)
        return await super().health()


async def test_prepare_speech_reads_a_fresh_health(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FreshWorker(free=(6000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    await prepare(share)
    assert worker.fresh_args and all(worker.fresh_args)


@pytest.mark.parametrize("free,frees", [(NEED_LARGE + 599, True), (NEED_LARGE + 600, False)])
async def test_the_600_mb_margin_is_pinned(tmp_path, free, frees):
    """Planning keeps the 600 MB margin: free + 0 - 600 must reach the need, so one MB short frees the chat model."""
    assert gs.MARGIN_DEFAULT_MB == 600
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(free, 9000)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    await prepare(share)
    assert bool(lm.unloads()) is frees


async def test_a_507_frees_a_model_even_when_health_says_it_fits(tmp_path):
    """The worker's number wins: health reads 9000 MB free (nothing to do) but the worker was short."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(9000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None and lm.unloads() == []
    ev = await prepare(share, short_by=SHORT)
    assert lm.unloads() == ["chat-1"] and ev["outcome"] == "freed"


async def test_short_by_gives_no_swap_credit(tmp_path):
    """Turbo resident would normally be credited as room the worker makes; after a 507 it already did."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(SHORT[1],), loaded=(TURBO,)),
                                      lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    assert await prepare(share) is None and lm.unloads() == []
    await prepare(share, short_by=SHORT)
    assert lm.unloads() == ["chat-1"]


async def test_short_by_never_frees_a_protected_model(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(9000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = ["*"]
    share.update({"protected": [CHAT]})
    await prepare(share, short_by=SHORT)
    assert lm.unloads() == []


async def test_short_by_is_capped_under_the_utterance_deadline(tmp_path, monkeypatch, caplog):
    from whisper_app.utterance import ENGINE_TIMEOUT_SEC
    assert gs.SHORT_RETRY_MAX_SEC < ENGINE_TIMEOUT_SEC
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(9000,)), lm=lm_with_chat())

    async def slow(**kw):
        await asyncio.sleep(5)

    monkeypatch.setattr(gs, "SHORT_RETRY_MAX_SEC", 0.05)
    monkeypatch.setattr(share, "_prepare_speech", slow)
    assert await prepare(share, short_by=SHORT) is None


async def test_the_cap_does_not_cancel_the_unloads_and_the_event_is_recorded(tmp_path, monkeypatch):
    """S2: the 8 s cap bounds the caller's wait only; the decision keeps running and still records its event."""
    share, tm, worker, lm, st = build(tmp_path, worker=CudaWorker(free=(9000,)), lm=lm_with_chat())
    st.data["gpu_share_may_unload"] = [CHAT]
    real = share._execute
    gate = asyncio.Event()

    async def slow_execute(domain, actions):
        await gate.wait()
        return await real(domain, actions)

    monkeypatch.setattr(share, "_execute", slow_execute)
    monkeypatch.setattr(gs, "SHORT_RETRY_MAX_SEC", 0.05)
    assert await prepare(share, short_by=SHORT) is None          # the caller gave up waiting
    assert lm.unloads() == []
    gate.set()
    for _ in range(100):
        if share.events():
            break
        await asyncio.sleep(0.02)
    assert lm.unloads() == ["chat-1"] and share.events()[0]["outcome"] == "freed"


class StaleHealthWorker(ChatAwareWorker):
    """Health claims plenty of room (so no up-front decision), but the worker's load is refused with its own 507
    while the chat model is resident."""

    async def _health(self):
        h = await super()._health()
        h["vram_free_mb"] = 9000
        return h

    async def transcribe(self, *a, **kw):
        self.transcribes += 1
        if self._chat_resident():
            raise WorkerVramInsufficient("507", NEED_LARGE, SHORT[1], [{"name": CHAT, "mb": 3134}])
        return await super(ChatAwareWorker, self).transcribe(*a, **kw)


async def test_a_job_507_frees_the_chat_model_then_runs_200(make_harness, wav):
    lm = lm_with_chat()
    worker = StaleHealthWorker(lm)
    h = await make_harness(worker=worker, text_transport=httpx.MockTransport(lm.handler))
    h.svc.db.set_setting("gpu_share_may_unload", [CHAT])
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("take.wav", f, "audio/wav")},
                                data={"model": "large-v3"})
    assert r.status_code == 200, r.text
    assert lm.unloads() == ["chat-1"]


async def test_a_job_chunk_retry_passes_the_507_numbers(h, wav):
    seen = []

    async def spy(**kw):
        seen.append(kw.get("short_by"))

    h.svc.gpu_share.prepare_speech = spy
    h.worker.transcribe_507 = 1
    done = await h.wait_status((await h.upload(wav, language="ar"))["id"])
    assert done["status"] == "done" and (3844, 3689) in seen


def _wy_req():
    a = (0.1 * np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)).astype(np.float32)
    return EngineRequest(pcm=a, language="en", model="turbo", worker_id=None, vocabulary=False)


async def test_a_wyoming_command_retries_once_after_a_507(make_harness):
    h = await make_harness()
    h.worker.transcribe_507 = 1
    seen = []
    real = h.svc.gpu_share.prepare_speech

    async def spy(**kw):
        seen.append(kw.get("short_by"))
        return await real(**kw)

    h.svc.gpu_share.prepare_speech = spy
    res = await h.svc.whisper_engine.transcribe(_wy_req())
    assert res.worker_id and (3844, 3689) in seen
    assert len(h.worker.calls) == 1                      # the 507 raised before the fake recorded a call


async def test_a_wyoming_command_gives_up_after_the_second_507(make_harness):
    h = await make_harness()
    h.worker.transcribe_507 = 2
    with pytest.raises(EngineError) as e:
        await h.svc.whisper_engine.transcribe(_wy_req())
    assert e.value.code == "no_vram"


async def test_live_retries_the_first_window_once_after_a_507(make_harness):
    from test_live import LiveFake, new_session, pcm, send
    h = await make_harness(worker=LiveFake())
    seen = []

    async def spy(**kw):
        seen.append(kw.get("short_by"))

    h.svc.gpu_share.prepare_speech = spy
    sid = await new_session(h)
    h.worker.transcribe_507 = 1
    r = await send(h, sid, 0, pcm(0, 4))
    assert r.status_code == 200, r.text
    assert (3844, 3689) in seen
    h.worker.transcribe_507 = 1                          # the session's one retry is spent: a later 507 surfaces
    r = await send(h, sid, 4000, pcm(4000, 4))
    assert r.status_code == 502
    assert seen.count((3844, 3689)) == 1
