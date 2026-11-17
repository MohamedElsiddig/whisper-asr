"""P8.1 item 5: the streaming dictation preview (docs/API-CONTRACT.md "P8.1 — Streaming preview").

A fake worker "hears" a scripted speaker: the pushed audio is a ramp (sample value = 0.05 + 0.03 * absolute time), so
the fake reads each window's t0 from its first sample and answers with the words fully inside the window — the
same trick as test_live.py. The preview's clock is a fake one the tests advance (0.4 s per push), while the
worker calls and the 0.8 s wait are real but tiny.
"""
import asyncio
import json
import os

import httpx
import numpy as np
import pytest

from conftest import FakeWorker
from test_dictations import ID, ID2, PASSWORD, lan, say, tag
from test_live import heard, timeline
from whisper_app import dictation_preview as dp
from whisper_app.workers import WorkerGate

SR = 16000
HDR = {"content-type": "audio/L16; rate=16000"}


class SpeakerFake(FakeWorker):
    def __init__(self, words=None, group=3):
        super().__init__()
        self.words, self.group = words or timeline(), group
        self.hold: asyncio.Event | None = None         # a run stalls here (in flight)
        self.windows: list[tuple[float, float]] = []

    async def transcribe(self, pcm_path, language, prompt, audio_sec, start_byte=0, length=None, model=None,
                         task="transcribe", words=False):
        await super().transcribe(pcm_path, language, prompt, audio_sec, start_byte, length, model, task)
        if self.hold is not None:
            await self.hold.wait()
        first = float(np.fromfile(pcm_path, dtype="<f4", count=1, offset=start_byte)[0])
        t0 = round((first - 0.05) / 0.03, 2)
        self.windows.append((t0, audio_sec))
        return {"language": language or self.detected,
                "segments": heard(self.words, t0, audio_sec, self.group)}


def ramp(t_from: float, t_to: float) -> bytes:
    t = np.arange(int(round(t_from * SR)), int(round(t_to * SR))) / SR
    return (np.clip(0.05 + 0.03 * t, -1, 1) * 32768).astype("<i2").tobytes()


def silence(sec: float) -> bytes:
    return bytes(int(sec * SR) * 2)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Take:
    """A client: pushes 0.4 s chunks of the ramp (or silence) at the preview's own cadence."""

    def __init__(self, h, clock, take_id=ID, client=None, prefix="/v1"):
        self.h, self.clock, self.id, self.c, self.prefix = h, clock, take_id, client or h.client, prefix
        self.sent = 0.0                                 # seconds pushed so far
        self.url = f"{prefix}/dictations/{take_id}/preview"

    async def open(self, **body):
        return await self.c.post(self.url, json={"model": "large-v3-turbo", "language": "en", **body})

    async def push(self, sec=0.4, quiet=False):
        chunk = silence(sec) if quiet else ramp(self.sent, self.sent + sec)
        r = await self.c.post(f"{self.url}/audio?offset={int(round(self.sent * SR))}", content=chunk, headers=HDR)
        self.sent += sec
        self.clock.t += sec
        return r

    async def until(self, sec, **kw):
        r = None
        while self.sent < sec - 1e-9:
            r = await self.push(**kw)
            assert r.status_code == 200, r.text
        return r.json()

    async def close(self):
        return await self.c.delete(self.url)


@pytest.fixture
async def ph(make_harness):
    h = await make_harness(worker=SpeakerFake())
    pv = h.svc.dictation_preview
    pv.clock = Clock()
    return h


def clock(h):
    return h.svc.dictation_preview.clock


def wid(h):
    return h.svc.pool.target(None)["id"]


def words(view):
    return (view["stable"] + " " + view["tentative"]).split()


# ------------------------------------------------------------------ the happy path
async def test_open_push_close_gives_stable_and_tentative_words(ph):
    t = Take(ph, clock(ph))
    r = await t.open(prompt="Names and terms: Sam", mode="dictate")
    assert r.status_code == 201
    assert r.json()["preview"] == "on" and r.json()["push_ms"] == 400 and r.json()["max_sec"] == 305
    view = await t.until(8.0)
    assert view["audio_sec"] == pytest.approx(8.0, abs=0.01) and view["seq"] >= 4 and view["busy"] is False
    assert view["language"] == "en" and view["stable"] and view["tentative"]
    expect = [f"w{i}" for i in range(len(words(view)))]
    assert words(view) == expect                           # nothing lost, nothing repeated, in order
    assert len(expect) >= 12                               # the speaker said 16 words by 8 s
    assert (await t.close()).status_code == 204
    assert (await t.close()).status_code == 404            # closed
    assert not [f for f in os.listdir(ph.svc.tmp) if f.startswith("preview-")]
    first = ph.worker.calls[0]
    assert first["prompt"].startswith("Names and terms: Sam") and first["language"] == "en"


async def test_same_id_twice_is_the_same_session(ph):
    t = Take(ph, clock(ph))
    assert (await t.open()).status_code == 201
    assert (await t.open()).status_code == 200


async def test_openai_prefix_and_status(ph):
    t = Take(ph, clock(ph), prefix="/openai/v1")
    assert (await t.open()).status_code == 201
    assert (await ph.client.get("/v1/dictations/preview/status")).json() == {"enabled": True, "push_ms": 400}


# ------------------------------------------------------------------ the run rule
async def test_no_run_before_one_second_of_audio_and_none_in_silence(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(0.8)
    assert ph.worker.calls == []                           # < 1 s: no first window yet
    await t.until(1.2)
    assert len(ph.worker.calls) == 1 and ph.worker.windows[0][0] == 0.0
    n = len(ph.worker.calls)
    await t.until(4.0, quiet=True)                         # a pause: no speech in the newest second
    assert len(ph.worker.calls) <= n + 1                   # (the newest second still held speech at the start)
    seen = len(ph.worker.calls)
    await t.until(6.0, quiet=True)
    assert len(ph.worker.calls) == seen


async def test_a_silent_take_never_runs_and_records_no_text(ph):
    t = Take(ph, clock(ph))
    await t.open()
    view = await t.until(3.0, quiet=True)
    assert ph.worker.calls == [] and view["stable"] == "" and view["tentative"] == ""
    await t.close()
    rec = ph.svc.dictation_preview.pop_stash(ID)
    assert rec["status"] == "unavailable" and rec["reason"] == "no_text" and rec["runs"] == 0


async def test_runs_are_spaced_and_one_at_a_time(ph):
    t = Take(ph, clock(ph))
    await t.open()
    ph.worker.hold = asyncio.Event()                       # the first run stalls in flight
    dp.WAIT_SEC, old = 0.05, dp.WAIT_SEC
    try:
        await t.until(2.0)
        assert len(ph.worker.calls) == 1                   # pushes while one is in flight start nothing
        ph.worker.hold.set()
        await asyncio.sleep(0.05)
        view = (await t.push()).json()
        assert view["seq"] >= 1
    finally:
        dp.WAIT_SEC = old
    gaps = len(ph.worker.calls)
    await t.until(6.0)
    assert len(ph.worker.calls) - gaps <= 6                # >= 0.6 s between starts: at most one per 2 pushes here


async def test_window_is_the_unfinished_tail_capped_at_12_s(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(30.0)
    assert all(length <= 12.0 + 1e-6 for _, length in ph.worker.windows)
    t0s = [w[0] for w in ph.worker.windows]
    assert t0s == sorted(t0s) and t0s[-1] > 10             # the window moved on with the final boundary
    view = (await t.push()).json()
    assert words(view)[:3] == ["w0", "w1", "w2"] and "w55" in words(view)


# ------------------------------------------------------------------ offsets and limits
async def test_duplicate_gap_and_bad_pushes(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(1.2)
    # a retry of audio already held is accepted and ignored
    r = await ph.client.post(f"{t.url}/audio?offset=0", content=ramp(0, 0.4), headers=HDR)
    assert r.status_code == 200 and r.json()["audio_sec"] == pytest.approx(1.2, abs=0.01)
    # a gap is filled with silence
    r = await ph.client.post(f"{t.url}/audio?offset={int(2.0 * SR)}", content=ramp(2.0, 2.4), headers=HDR)
    assert r.json()["audio_sec"] == pytest.approx(2.4, abs=0.01)
    assert (await ph.client.post(f"{t.url}/audio?offset=x", content=b"\0\0", headers=HDR)).status_code == 422
    assert (await ph.client.post(f"{t.url}/audio?offset=0", content=b"\0\0\0", headers=HDR)).status_code == 422
    assert (await ph.client.post(f"{t.url}/audio?offset=0", content=b"\0\0",
                                 headers={"content-type": "audio/wav"})).status_code == 422
    assert (await ph.client.post(f"{t.url}/audio?offset=0", content=b"\0\0",
                                 headers={"content-type": "audio/L16; rate=44100"})).status_code == 422
    big = await ph.client.post(f"{t.url}/audio?offset=0", content=silence(5.5), headers=HDR)
    assert big.status_code == 413 and big.json()["error"]["code"] == "push_too_large"
    over = await ph.client.post(f"{t.url}/audio?offset={int(304 * SR)}", content=silence(2), headers=HDR)
    assert over.status_code == 413 and over.json()["error"]["code"] == "too_long"


async def test_unknown_take_and_bad_id_and_body(ph):
    r = await ph.client.post(f"/v1/dictations/{ID2}/preview/audio?offset=0", content=b"\0\0", headers=HDR)
    assert r.status_code == 404 and r.json()["error"]["code"] == "preview_not_found"
    assert (await Take(ph, clock(ph), take_id="short").open()).status_code == 422
    t = Take(ph, clock(ph))
    r = await ph.client.post(t.url, json={"model": "large-v3-turbo", "oops": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"
    assert (await ph.client.post(t.url, json={"mode": "dance"})).status_code == 422
    assert (await ph.client.post(t.url, json={"prompt": "x" * 2001})).status_code == 422


# ------------------------------------------------------------------ unavailable
async def reason(r):
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "preview_unavailable"
    return r.json()["reason"]


async def test_unavailable_reasons(ph, monkeypatch):
    c = clock(ph)
    # the console switch
    assert (await ph.client.put("/api/settings", json={"dictation_live_preview": False})).status_code == 200
    assert await reason(await Take(ph, c).open()) == "preview_off"
    assert (await ph.client.put("/api/settings", json={"dictation_live_preview": True})).status_code == 200
    # Parakeet reads English only: Auto and Arabic have no preview, English has
    assert await reason(await Take(ph, c).open(model="parakeet-v2", language="auto")) == "english_only"
    assert await reason(await Take(ph, c).open(model="parakeet-v2", language="ar")) == "english_only"
    ph.worker.installed.add("parakeet-v2")
    # the dialect Turbo is a listener-only model
    assert await reason(await Take(ph, c).open(model="turbo-ar")) == "model"
    # a model that is not downloaded
    ph.worker.installed.discard("mlx-community/whisper-large-v3-mlx")
    await ph.svc.pool.probe(ph.svc.pool.target(None), True)
    assert await reason(await Take(ph, c, take_id=ID2).open(model="large-v3")) == "model_missing"
    # a cloud worker (audio never leaves for a preview)
    row = ph.svc.pool.target(None)
    monkeypatch.setattr(ph.svc.pool, "target", lambda _i: {**dict(row), "kind": "cloud", "provider": "groq"})
    assert await reason(await Take(ph, c, take_id="cloud-take-1").open()) == "cloud"


async def test_too_many_and_offline(ph):
    c = clock(ph)
    for i in range(dp.MAX_PER_KEY):
        assert (await Take(ph, c, take_id=f"take-number-{i}").open()).status_code == 201
    assert await reason(await Take(ph, c, take_id="take-number-9").open()) == "too_many"      # per key
    pv = ph.svc.dictation_preview
    for i in range(dp.MAX_SESSIONS - dp.MAX_PER_KEY):                                          # in all
        pv.sessions[f"other-{i}-aaaa"] = pv.sessions["take-number-0"].__class__(**{
            **vars(pv.sessions["take-number-0"]), "id": f"other-{i}-aaaa", "key_id": f"k{i}"})
    assert await reason(await Take(ph, c, take_id="take-number-8").open()) == "too_many"
    ph.worker.online = False
    await ph.svc.pool.probe(ph.svc.pool.target(None), True)
    ph.svc.dictation_preview.sessions.clear()
    r = await Take(ph, c, take_id="take-offline-1").open()
    assert r.status_code == 503 and r.json()["error"]["code"] == "worker_offline"


async def test_unavailable_is_recorded_for_the_history_entry(ph, wav):
    ph.worker.installed.clear()
    await ph.svc.pool.probe(ph.svc.pool.target(None), True)
    assert await reason(await Take(ph, clock(ph)).open()) == "model_missing"
    ph.worker.installed.update({"mlx-community/whisper-large-v3-turbo"})
    await ph.svc.pool.probe(ph.svc.pool.target(None), True)
    r = await say(ph, wav, headers=tag())
    assert r.status_code == 200
    step = (await ph.client.get(f"/api/dictations/{ID}")).json()["steps"]["preview"]
    assert step == {"status": "unavailable", "reason": "model_missing"}


# ------------------------------------------------------------------ the gate: lowest priority
async def test_try_acquire_live_only_when_fully_free():
    g = WorkerGate()
    assert await g.try_acquire_live() and g.holder == "live"
    assert not await g.try_acquire_live()                  # a live slice / utterance holds it
    g.release()
    await g.acquire_batch()
    assert not await g.try_acquire_live()                  # a batch chunk holds it
    g.release()
    g.live_waiting = 1                                     # a live slice is waiting
    assert not await g.try_acquire_live()
    g.live_waiting = 0
    assert await g.try_acquire_live()
    g.release()


async def test_busy_worker_means_busy_answer_not_an_error_and_a_later_run(ph):
    t = Take(ph, clock(ph))
    await t.open()
    gate = ph.svc.pool.gate(wid(ph))
    await gate.acquire_batch()                             # a batch chunk is in flight
    view = await t.until(2.0)
    assert view["busy"] is True and ph.worker.calls == [] and view["stable"] == ""
    gate.release()
    view = await t.until(3.2)
    assert view["busy"] is False and ph.worker.calls and view["tentative"]


async def test_a_running_batch_job_keeps_the_preview_off_the_worker(ph):
    ph.svc.dictation_preview.batch_active = lambda w: True
    t = Take(ph, clock(ph))
    await t.open()
    view = await t.until(3.0)
    assert view["busy"] is True and ph.worker.calls == []


async def test_busy_for_five_seconds_is_recorded_as_paused(ph):
    ph.svc.dictation_preview.batch_active = lambda w: True
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(9.0)
    await t.close()
    rec = ph.svc.dictation_preview.pop_stash(ID)
    assert rec["status"] == "paused" and rec["busy_skips"] >= 3 and rec["runs"] == 0


async def test_home_assistant_waits_for_at_most_the_one_run_in_flight(ph):
    t = Take(ph, clock(ph))
    await t.open()
    ph.worker.hold = asyncio.Event()
    dp.WAIT_SEC, old = 0.05, dp.WAIT_SEC
    try:
        await t.until(1.2)                                 # a run is now in flight on the worker
        assert len(ph.worker.calls) == 1
        gate = ph.svc.pool.gate(wid(ph))
        utterance = asyncio.create_task(gate.acquire_live())     # what Wyoming/Home Assistant does
        await asyncio.sleep(0.02)
        assert not utterance.done()                        # behind the one in-flight run ...
        ph.worker.hold.set()
        await asyncio.wait_for(utterance, 1.0)             # ... and released the moment it ends
        # while the utterance holds the worker, the preview starts nothing
        before = len(ph.worker.calls)
        view = await t.until(4.0)
        assert view["busy"] is True and len(ph.worker.calls) == before
        gate.release()
    finally:
        dp.WAIT_SEC = old


async def test_a_slow_run_never_stalls_the_push(ph):
    t = Take(ph, clock(ph))
    await t.open()
    ph.worker.hold = asyncio.Event()
    dp.WAIT_SEC, old = 0.05, dp.WAIT_SEC
    try:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await t.until(1.6)
        assert loop.time() - t0 < 1.5                      # answered with the newest text, run still going
    finally:
        dp.WAIT_SEC = old
        ph.worker.hold.set()


# ------------------------------------------------------------------ Auto language
async def test_auto_waits_for_the_language_check_then_shows_words(ph):
    ph.worker.detected, ph.worker.detect_prob = "en", 0.95
    t = Take(ph, clock(ph))
    await t.open(language="auto")
    view = await t.until(1.2)
    assert view["language"] is None and view["stable"] == "" and view["tentative"] == ""   # < 1.5 s of speech
    assert ph.worker.detect_calls == [] and ph.worker.calls == []
    view = await t.until(2.4)
    assert view["language"] == "en" and view["tentative"]
    assert len(ph.worker.detect_calls) == 1 and ph.worker.calls[0]["language"] == "en"


async def test_auto_unsure_checks_at_most_twice_and_shows_nothing_until_then(ph):
    ph.worker.detect_probs = {"ar": 0.45, "en": 0.4}
    t = Take(ph, clock(ph))
    await t.open(language="auto")
    view = await t.until(5.0)
    assert len(ph.worker.detect_calls) == 1 and view["tentative"] == ""     # waited, did not re-detect per window
    view = await t.until(9.0)
    assert len(ph.worker.detect_calls) == 2 and view["language"] == "ar"    # the better of ar/en, fixed
    assert view["tentative"] or view["stable"]


# ------------------------------------------------------------------ failures never touch the take
async def test_a_failing_worker_stops_the_preview_but_the_final_upload_is_identical(ph, wav):
    t = Take(ph, clock(ph))
    await t.open()
    ph.worker.fail = "boom"
    codes = [(await t.push()).status_code for _ in range(4)]
    assert 502 in codes and codes[0] == 200                # the run that failed answers the push that started it
    r = await t.push()
    assert r.status_code == 502 and r.json()["error"]["code"] == "worker_failed"
    assert (await t.close()).status_code == 204
    rec = ph.svc.dictation_preview.pop_stash(ID)
    assert rec["status"] == "failed" and "boom" not in json.dumps(rec)
    ph.worker.fail = None
    after = await say(ph, wav, headers=tag())
    plain = await say(ph, wav, headers=tag(ID2))
    assert after.status_code == plain.status_code == 200
    assert after.json()["text"] == plain.json()["text"]


async def test_the_final_job_is_the_same_with_and_without_a_preview(ph, wav):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(5.0)
    await t.close()
    with_preview = await say(ph, wav, headers=tag())
    without = await say(ph, wav, headers=tag(ID2))
    assert {**with_preview.json(), "dictation_id": 0} == {**without.json(), "dictation_id": 0}
    jobs = (await ph.client.get("/api/jobs?limit=10")).json()["items"]
    a, b = [(j["model"], j["language_req"], j["task"], j["source"]) for j in jobs]
    assert a == b


async def test_one_507_is_retried_once_and_the_preview_goes_on(ph):
    ph.worker.transcribe_507 = 1
    t = Take(ph, clock(ph))
    await t.open()
    view = await t.until(3.0)
    assert view["tentative"] or view["stable"]


# ------------------------------------------------------------------ sweep, caps, cleanup
async def test_idle_sweep_removes_the_session_and_its_temp_files(ph):
    pv = ph.svc.dictation_preview
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(2.0)
    clock(ph).t += dp.IDLE_SEC + 1
    assert pv.sweep() == [ID]
    assert pv.sessions == {}
    assert not [f for f in os.listdir(ph.svc.tmp) if f.startswith("preview-")]
    assert (await ph.client.post(f"{t.url}/audio?offset=0", content=b"\0\0", headers=HDR)).status_code == 404


async def test_a_take_is_never_open_longer_than_the_cap(ph):
    pv = ph.svc.dictation_preview
    t = Take(ph, clock(ph))
    await t.open()
    for _ in range(3):
        clock(ph).t += dp.IDLE_SEC - 1
        await t.push()
    clock(ph).t += dp.MAX_OPEN_SEC
    assert pv.sweep() == [ID]


async def test_close_all_and_restart_leave_nothing(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(2.0)
    await ph.svc.dictation_preview.close_all()
    assert not [f for f in os.listdir(ph.svc.tmp) if f.startswith("preview-")]


# ------------------------------------------------------------------ history: a small record, never the text
async def test_history_keeps_only_the_small_record(ph, wav, caplog):
    caplog.set_level("DEBUG")
    t = Take(ph, clock(ph))
    await t.open(language="auto", model="large-v3-turbo")
    ph.worker.detected, ph.worker.detect_prob = "en", 0.95
    await t.until(6.0)
    await t.close()
    assert (await say(ph, wav, headers=tag())).status_code == 200
    entry = (await ph.client.get(f"/api/dictations/{ID}")).json()
    step = entry["steps"]["preview"]
    assert step["status"] == "shown" and step["runs"] >= 1 and step["first_text_sec"] >= 1.0
    assert step["model"] == "turbo" or "turbo" in step["model"]
    assert set(step) <= {"status", "reason", "model", "language", "first_text_sec", "runs", "busy_skips", "sec"}
    blob = json.dumps(entry) + caplog.text
    assert "w7" not in blob and "w8" not in blob            # no preview word anywhere in the entry or logs
    row = ph.svc.db.one("SELECT steps FROM dictations WHERE id=?", (ID,))["steps"]
    assert "w7" not in row
    assert entry["status"] == "ok"                              # the preview never changes the derived status


async def test_no_record_without_a_preview_or_with_history_off(ph, wav):
    assert (await say(ph, wav, headers=tag())).status_code == 200
    assert "preview" not in (await ph.client.get(f"/api/dictations/{ID}")).json()["steps"]
    await ph.client.put("/api/settings", json={"dictation_history": False})
    t = Take(ph, clock(ph), take_id=ID2)
    await t.open()
    await t.until(2.0)
    await t.close()
    await say(ph, wav, headers=tag(ID2))
    assert (await ph.client.get(f"/api/dictations/{ID2}")).status_code == 404


# ------------------------------------------------------------------ keys, settings, modes
@pytest.fixture
async def keyed(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness(worker=SpeakerFake())
    h.svc.dictation_preview.clock = Clock()
    h.svc.auth.set_password(PASSWORD)
    _, a = h.svc.api_keys.create("Mac A", ["v1"])
    _, b = h.svc.api_keys.create("Mac B", ["v1"])
    async with lan(h.app, a) as ca, lan(h.app, b) as cb:
        yield h, ca, cb


async def test_a_session_belongs_to_the_key_that_opened_it(keyed):
    h, ca, cb = keyed
    ta, tb = Take(h, clock(h), client=ca), Take(h, clock(h), client=cb)
    assert (await ta.open()).status_code == 201
    await ta.until(1.2)
    assert (await tb.push()).status_code == 404                       # another key: not found
    assert (await tb.close()).status_code == 404
    assert (await tb.open()).status_code == 404                       # cannot take over the id
    assert (await ta.push()).status_code == 200
    assert (await ta.close()).status_code == 204
    anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                             base_url="http://192.168.1.50:9000")
    async with anon:
        assert (await anon.post(f"/v1/dictations/{ID}/preview", json={})).status_code == 401


async def test_translate_and_edit_previews_transcribe_the_source(ph):
    for i, mode in enumerate(("translate", "edit")):
        t = Take(ph, clock(ph), take_id=f"take-mode-{i}-aaaa")
        assert (await t.open(mode=mode)).status_code == 201
        await t.until(2.0)
        assert all(c["task"] == "transcribe" for c in ph.worker.calls)   # never the translate task
        await t.close()


async def test_master_switch_in_settings_and_dictate_info(ph):
    s = (await ph.client.get("/api/settings")).json()
    assert s["dictation_live_preview"] is True
    assert (await ph.client.put("/api/settings", json={"dictation_live_preview": "no"})).status_code == 422
    assert (await ph.client.put("/api/settings", json={"dictation_live_preview": None})).status_code == 422
    assert (await ph.client.put("/api/settings", json={"dictation_live_preview": False})).json()["dictation_live_preview"] is False
    info = (await ph.client.get("/api/dictate")).json()
    assert info["preview"] == {"master": False, "enabled": None}
    assert (await ph.client.get("/v1/dictations/preview/status")).json()["enabled"] is False


# ------------------------------------------------------------------ Live is unchanged and unaffected
async def test_a_preview_does_not_touch_live_delay_or_sessions(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(3.0)
    assert ph.svc.live.rtt == {} and ph.svc.live.sessions == {}
    assert (await ph.client.get("/api/live/sessions/nope")).status_code in (404, 405)


# ------------------------------------------------------------------ review fixes
async def test_try_acquire_live_never_jumps_a_queued_batch_call():
    g = WorkerGate()
    await g.acquire_batch()
    waiter = asyncio.create_task(g.acquire_batch())          # a batch call queued behind the holder
    await asyncio.sleep(0.01)
    g.release()                                              # released, the waiter has not resumed yet
    assert not g.free and not await g.try_acquire_live()
    await waiter
    g.release()
    assert g.free and await g.try_acquire_live()
    g.release()


async def test_parallel_opens_respect_the_caps_and_the_id(ph):
    c = clock(ph)
    same = await asyncio.gather(*(Take(ph, c).open() for _ in range(4)))
    assert sorted(r.status_code for r in same) == [200, 200, 200, 201]       # one session
    assert len(ph.svc.dictation_preview.sessions) == 1
    many = await asyncio.gather(*(Take(ph, c, take_id=f"parallel-{i}-aaaa").open() for i in range(6)))
    assert sum(r.status_code == 201 for r in many) == dp.MAX_PER_KEY - 1
    assert len(ph.svc.dictation_preview.sessions) <= dp.MAX_PER_KEY


async def test_offset_must_be_digits_and_a_chunked_body_is_capped(ph):
    t = Take(ph, clock(ph))
    await t.open()
    for bad in ("%C2%B2", "-1", "1e3", "1234567890", ""):
        assert (await ph.client.post(f"{t.url}/audio?offset={bad}", content=b"\0\0", headers=HDR)).status_code == 422

    async def chunks():
        for _ in range(8):                                    # no Content-Length: 8 x 32 KB = 8 s
            yield silence(1.0)
    r = await ph.client.post(f"{t.url}/audio?offset=0", content=chunks(), headers=HDR)
    assert r.status_code == 413 and r.json()["error"]["code"] == "push_too_large"
    assert ph.svc.dictation_preview.sessions[ID].samples == 0


async def test_close_all_cancels_a_run_in_flight(ph):
    t = Take(ph, clock(ph))
    await t.open()
    ph.worker.hold = asyncio.Event()
    dp.WAIT_SEC, old = 0.05, dp.WAIT_SEC
    try:
        await t.until(1.2)
    finally:
        dp.WAIT_SEC = old
    task = ph.svc.dictation_preview.sessions[ID].task
    await ph.svc.dictation_preview.close_all()
    assert task.done()
    assert not [f for f in os.listdir(ph.svc.tmp) if f.startswith("preview-")]


async def test_the_stash_belongs_to_the_key(keyed):
    h, ca, cb = keyed
    ta = Take(h, clock(h), client=ca)
    await ta.open()
    await ta.close()
    pv = h.svc.dictation_preview
    assert pv.pop_stash(ID, None) is None and pv.pop_stash(ID, "someone-else") is None
    assert len(pv.stash) == 1


async def test_clear_all_history_leaves_open_preview_files(ph):
    t = Take(ph, clock(ph))
    await t.open()
    await t.until(2.0)
    open_file = os.path.join(ph.svc.tmp, "preview-keepme.L.f32")
    open(open_file, "wb").write(b"x")
    r = await ph.client.post("/api/history/clear", json={"confirm": True})
    assert r.status_code == 202
    await asyncio.wait_for(ph.svc.history.wait(), 20)
    assert os.path.exists(open_file)                          # an open preview's PCM belongs to the page still open
