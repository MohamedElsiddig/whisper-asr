"""#96 Live translation subtitles: POST /api/live/sessions/{id}/translate holds the text model for the session.

The text model is faked at its seams (`generate`, `_hold`, `end_run`): no LM Studio, no Mac, no paid provider.
"""
import asyncio

import pytest
from test_live import IDLE_EXPIRE_SEC, LiveFake, new_session, pcm, send

from whisper_app.worker_client import WorkerVramInsufficient

ARABIC = "صباح الخير"


class Rig:
    def __init__(self):
        self.holds, self.ends, self.gen, self.begin = [], [], [], []


@pytest.fixture
async def rig(make_harness, monkeypatch):
    h = await make_harness(worker=LiveFake())
    assert (await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen"})).status_code == 200
    r = Rig()
    tm = h.svc.text_models

    async def hold(cfg, *, release_whisper, **kw):
        assert release_whisper is False                  # Live must never release Whisper
        r.holds.append(cfg["source"])
        return {"key": ("lmstudio", "qwen"), "gpu": None}

    async def end(token):
        if token is not None:                            # translate()'s per-call end_run(None) is a no-op
            r.ends.append(token)

    async def begin(*a, **k):
        r.begin.append(1)                                # begin_run would release Whisper

    async def generate(system, user, max_tokens=None, timeout=None):
        r.gen.append(user)
        return "Good morning"

    monkeypatch.setattr(tm, "_hold", hold)
    monkeypatch.setattr(tm, "end_run", end)
    monkeypatch.setattr(tm, "begin_run", begin)
    monkeypatch.setattr(tm, "generate", generate)
    r.h = h
    return r


async def tr(h, sid, text=ARABIC, source="ar"):
    return await h.client.post(f"/api/live/sessions/{sid}/translate", json={"text": text, "source": source})


async def test_model_held_once_for_many_lines_and_released_on_delete(rig):
    h = rig.h
    sid = await new_session(h)
    for _ in range(3):
        r = await tr(h, sid)
        assert r.status_code == 200, r.text
        assert r.json() == {"text": "Good morning", "target": "en", "source": "ar", "model": "qwen",
                            "engine": "local", "skipped": False}
    assert len(rig.holds) == 1 and len(rig.gen) == 3 and rig.begin == [] and rig.ends == []
    assert (await h.client.delete(f"/api/live/sessions/{sid}")).status_code == 204
    assert len(rig.ends) == 1


async def test_released_on_expiry(rig):
    h = rig.h
    now = [1000.0]
    h.svc.live.clock = lambda: now[0]
    sid = await new_session(h)
    assert (await tr(h, sid)).status_code == 200
    now[0] += IDLE_EXPIRE_SEC + 1
    assert h.svc.live.sweep() == [sid]
    await asyncio.sleep(0.01)
    assert len(rig.ends) == 1


async def test_english_source_is_skipped_without_holding(rig):
    sid = await new_session(rig.h)
    r = await tr(rig.h, sid, "Hello there", "en")
    assert r.status_code == 200 and r.json()["skipped"] is True and r.json()["text"] == "Hello there"
    assert rig.holds == [] and rig.gen == []


async def test_no_text_model_is_409(make_harness):
    h = await make_harness(worker=LiveFake())
    h.svc.text_models.ready = lambda: (False, "nothing picked")
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    sid = await new_session(h)
    r = await tr(h, sid)
    assert r.status_code == 409 and r.json()["error"].startswith("No text model")


async def test_lm_studio_down_is_502_and_never_falls_back_to_cloud(make_harness, monkeypatch):
    h = await make_harness(worker=LiveFake())                # default transport: LM Studio unreachable
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen", "cloud_allowed": False})
    cloud = []
    monkeypatch.setattr(h.svc.text_models, "_cloud_generate", lambda *a, **k: cloud.append(1), raising=False)
    sid = await new_session(h)
    r = await tr(h, sid)
    assert r.status_code == 502 and cloud == []


async def test_unknown_session_and_validation(rig):
    assert (await tr(rig.h, "nope")).status_code == 404
    sid = await new_session(rig.h)
    assert (await tr(rig.h, sid, "  ")).status_code == 422


async def test_requires_the_app_password(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    settings.auth_trust_loopback = False
    h = await make_harness(worker=LiveFake())
    h.svc.auth.set_password("pw-123456")
    r = await tr(h, "x")
    assert r.status_code == 401


async def test_a_507_drops_the_hold_and_later_calls_409(make_harness, monkeypatch):
    class Short(LiveFake):
        n = 0

        async def transcribe(self, *a, **k):
            Short.n += 1
            if Short.n == 1:
                raise WorkerVramInsufficient("no room", need_mb=3000, free_mb=100)
            return await super().transcribe(*a, **k)

    h = await make_harness(worker=Short())
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen"})
    ends = []

    async def hold(cfg, **kw):
        return {"key": ("lmstudio", "qwen"), "gpu": None}

    async def end(token):
        if token is not None:
            ends.append(token)

    async def generate(*a, **k):
        return "Hi"

    async def room(**k):
        return None

    tm = h.svc.text_models
    monkeypatch.setattr(tm, "_hold", hold)
    monkeypatch.setattr(tm, "end_run", end)
    monkeypatch.setattr(tm, "generate", generate)
    monkeypatch.setattr(h.svc.gpu_share, "prepare_speech", room)
    sid = await new_session(h)
    assert (await tr(h, sid)).status_code == 200 and ends == []
    assert (await send(h, sid, 0, pcm(0, 4))).status_code == 200      # the retry succeeds
    assert len(ends) == 1
    r = await tr(h, sid)
    assert r.status_code == 409 and r.json()["reason"] == "subtitles_off"
    assert r.json()["error"] == "not enough GPU memory for the text model."


async def _slow_hold_rig(make_harness, monkeypatch, worker=None):
    h = await make_harness(worker=worker or LiveFake())
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen"})
    ends, gate, started = [], asyncio.Event(), asyncio.Event()

    async def hold(cfg, **kw):
        started.set()
        await gate.wait()
        return {"key": ("lmstudio", "qwen"), "gpu": None}

    async def end(token):
        if token is not None:
            ends.append(token)

    async def room(**k):
        return None

    tm = h.svc.text_models
    monkeypatch.setattr(tm, "_hold", hold)
    monkeypatch.setattr(tm, "end_run", end)
    monkeypatch.setattr(h.svc.gpu_share, "prepare_speech", room)
    return h, ends, gate, started


async def test_hold_in_flight_during_end_is_released_not_leaked(make_harness, monkeypatch):
    h, ends, gate, started = await _slow_hold_rig(make_harness, monkeypatch)
    sid = await new_session(h)
    s = h.svc.live.get(sid)
    t = asyncio.create_task(tr(h, sid))
    await started.wait()
    assert (await h.client.delete(f"/api/live/sessions/{sid}")).status_code == 204   # not blocked by the hold
    assert ends == []
    gate.set()
    r = await t
    assert r.status_code == 409 and r.json()["reason"] == "subtitles_off"
    assert len(ends) == 1 and s.tr_token is None


async def test_hold_in_flight_during_507_is_released_not_leaked(make_harness, monkeypatch):
    class Short(LiveFake):
        n = 0

        async def transcribe(self, *a, **k):
            Short.n += 1
            if Short.n == 1:
                raise WorkerVramInsufficient("no room", need_mb=3000, free_mb=100)
            return await super().transcribe(*a, **k)

    h, ends, gate, started = await _slow_hold_rig(make_harness, monkeypatch, Short())
    sid = await new_session(h)
    s = h.svc.live.get(sid)
    t = asyncio.create_task(tr(h, sid))
    await started.wait()
    assert (await send(h, sid, 0, pcm(0, 4))).status_code == 200
    gate.set()
    r = await t
    assert r.status_code == 409 and r.json()["reason"] == "subtitles_off"
    assert len(ends) == 1 and s.tr_token is None
