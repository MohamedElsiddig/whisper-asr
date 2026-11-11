"""P10 MW2: /api/wyoming (listeners CRUD, start/stop, self-test), History for `keep_in_history`, the publish
override. The app runs with the fake worker; listeners bind 127.0.0.1 inside a high test range.
"""
import asyncio
import base64
import logging
import os
import wave
from pathlib import Path

import numpy as np
import pytest
from wyoming.client import AsyncTcpClient

from test_wyoming_server import SAY, describe, error_code, quiet_disconnect, send_request, silence, text_of, tone
from whisper_app.main import create_app

FROM, TO = 47200, 47299
PASSWORD = "let-me-in-42"
EVIL = {"Origin": "http://evil.example"}


@pytest.fixture
def wy_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{TO}"
    return settings


@pytest.fixture
async def wy(wy_settings, make_harness):
    h = await make_harness()
    h.worker.segments = list(SAY)
    return h


async def add(h, **kw):
    r = await h.client.post("/api/wyoming/listeners", json={"name": "Assist EN", "port": FROM, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def ask(port: int, pcm: bytes):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        return await send_request(c, pcm)
    finally:
        await quiet_disconnect(c)


def jobs(h) -> list:
    return h.svc.db.all("SELECT * FROM jobs ORDER BY created_at")


async def wait_for(cond, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not cond():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.02)


# ---------------------------------------------------------------- overview + CRUD
async def test_overview_when_empty(wy):
    r = await wy.client.get("/api/wyoming")
    assert r.status_code == 200
    ov = r.json()
    assert ov["bind"] == "127.0.0.1" and ov["ports"] == {"from": FROM, "to": TO} and ov["published"] is False
    # QA3: the harness has no host file, so the platform is unknown: not "visible", and the overview says so
    assert ov["peer_visible"] is False and ov["platform"] == "unknown" and ov["warnings"] == ["peer_unknown"]
    assert ov["limits"] == {"max_listeners": 8, "max_conn": 4, "max_conn_total": 16, "idle_sec": 30,
                            "max_conn_sec": 300, "max_utterance_sec": 30}
    assert {9000, 9001, 10320, 10400, 1234} <= set(ov["reserved_ports"])
    assert not {10200, 10201} & set(ov["reserved_ports"])     # 30 Oct: free for HA's usual Wyoming ports
    assert [p["key"] for p in ov["presets"]] == ["assist_en", "assist_ar", "speak_en", "speak_ar"]
    # MT: tts engines exist; S5: the LFM3 preset is gone, none is gated
    assert [(p["available"], p["reason"]) for p in ov["presets"]] == [(True, None)] * 4
    assert ov["listeners"] == []


async def test_create_get_patch_delete(wy):
    created = await add(wy, allow=["192.168.1.60"])
    lid = created["id"]
    assert created["state"] == "listening" and created["reason"] is None and created["info_languages"] == ["en"]
    assert created["allow"] == ["192.168.1.60"] and created["recent"] == [] and created["connections"] == 0
    for k in ("denied", "refused_cap", "closed_lifetime"):
        assert created[k] == 0
    assert (await describe(FROM)).asr[0].name == "Assist EN"
    got = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()
    assert got["id"] == lid and got["port"] == FROM
    r = await wy.client.patch(f"/api/wyoming/listeners/{lid}", json={"name": "Assist AR", "language": "ar",
                                                                   "model": "large-v3", "port": FROM + 2})
    assert r.status_code == 200 and r.json()["state"] == "listening" and r.json()["info_languages"] == ["ar"]
    info = await describe(FROM + 2)
    assert info.asr[0].name == "Assist AR" and info.asr[0].models[0].languages == ["ar"]
    ov = (await wy.client.get("/api/wyoming")).json()
    assert [x["id"] for x in ov["listeners"]] == [lid]
    assert (await wy.client.delete(f"/api/wyoming/listeners/{lid}")).status_code == 204
    assert (await wy.client.get(f"/api/wyoming/listeners/{lid}")).status_code == 404
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", FROM + 2)
    for method, path in (("patch", ""), ("delete", ""), ("post", "/start"), ("post", "/stop"), ("post", "/test")):
        kw = {"json": {"name": "x"}} if method == "patch" else {}
        r = await getattr(wy.client, method)(f"/api/wyoming/listeners/{lid}{path}", **kw)
        assert r.status_code == 404 and r.json()["code"] == "not_found", (method, path)


@pytest.mark.parametrize("payload,code,field", [
    ({"port": FROM - 1}, "port_out_of_range", "port"),
    ({"port": 9000}, "port_out_of_range", "port"),
    ({"name": ""}, "bad_name", "name"),
    ({"language": "fr"}, "bad_language", "language"),
    ({"model": "tiny"}, "bad_model", "model"),
    ({"allow": ["not-an-ip"]}, "bad_allow", "allow"),
    ({"voice": "af_heart"}, "not_applicable", "voice"),
    ({"worker_id": "no-such-worker"}, "unknown_worker", "worker_id"),
    ({"type": "tts", "engine": "paradee", "keep_in_history": True}, "not_for_tts", "keep_in_history"),
])
async def test_create_422_has_code_and_field(wy, payload, code, field):
    r = await wy.client.post("/api/wyoming/listeners", json={"name": "Assist EN", "port": FROM, **payload})
    assert r.status_code == 422
    body = r.json()
    assert (body["code"], body["field"]) == (code, field) and body["error"] == body["detail"]
    assert (await wy.client.get("/api/wyoming")).json()["listeners"] == []


async def test_patch_422_and_unknown_fields(wy):
    lid = (await add(wy))["id"]
    r = await wy.client.patch(f"/api/wyoming/listeners/{lid}", json={"type": "tts"})
    assert r.status_code == 422 and (r.json()["code"], r.json()["field"]) == ("type_immutable", "type")
    other = await add(wy, name="Other", port=FROM + 1)
    r = await wy.client.patch(f"/api/wyoming/listeners/{other['id']}", json={"port": FROM})
    assert (r.json()["code"], r.json()["field"]) == ("port_taken", "port")
    r = await wy.client.patch(f"/api/wyoming/listeners/{other['id']}", json={"name": "assist en"})
    assert (r.json()["code"], r.json()["field"]) == ("name_taken", "name")
    assert (await wy.client.post("/api/wyoming/listeners", json={"name": "x", "port": FROM + 3,
                                                                 "bind": "0.0.0.0"})).status_code == 422
    assert (await wy.client.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": "yes"})).status_code == 422
    assert (await wy.client.put(f"/api/wyoming/listeners/{lid}", json={"name": "x"})).status_code == 405


async def test_patch_ignores_nulls_where_null_means_nothing(wy):
    """N3: PATCH drops an explicit null on fields without an "unset" state, exactly like POST; null still clears
    worker_id (and is accepted for model / fallback_model / voice, where the store decides)."""
    created = await add(wy, allow=["192.168.1.60"], keep_in_history=True, language="ar", model="large-v3")
    lid = created["id"]
    nulls = {k: None for k in ("enabled", "allow_any", "keep_in_history", "vocabulary", "allow", "type", "name",
                               "port", "language", "engine")}
    r = await wy.client.patch(f"/api/wyoming/listeners/{lid}", json=nulls)
    assert r.status_code == 200, r.text
    after = r.json()
    for k in nulls:
        assert after[k] == created[k], k
    assert after["state"] == "listening"
    # the same nulls on POST are the defaults
    r = await wy.client.post("/api/wyoming/listeners", json={**nulls, "name": "Nulls", "port": FROM + 1})
    assert r.status_code == 201 and r.json()["allow"] == [] and r.json()["enabled"] is True
    # meaningful nulls: model null = the default model; worker_id / fallback_model / voice null = none
    r = await wy.client.patch(f"/api/wyoming/listeners/{lid}", json={"model": None, "worker_id": None,
                                                                   "fallback_model": None, "voice": None})
    assert r.status_code == 200 and r.json()["model"] == "turbo" and r.json()["worker_id"] is None
    # POST with name / port null still fails validation the same way as leaving them out
    r = await wy.client.post("/api/wyoming/listeners", json={"name": None, "port": FROM + 2})
    assert (r.json()["code"], r.json()["field"]) == ("bad_name", "name")


async def test_too_many_listeners(wy):
    wy.svc.wyoming_listeners.max_listeners = 2
    await add(wy)
    await add(wy, name="B", port=FROM + 1, type="tts", engine="paradee", voice="af_heart")
    r = await wy.client.post("/api/wyoming/listeners", json={"name": "C", "port": FROM + 2})
    assert r.status_code == 422 and r.json()["code"] == "too_many_listeners" and "field" not in r.json()


async def test_writes_refuse_a_cross_site_browser(wy):
    lid = (await add(wy))["id"]
    calls = [("post", "/api/wyoming/listeners", {"name": "x", "port": FROM + 1}),
             ("patch", f"/api/wyoming/listeners/{lid}", {"name": "y"}),
             ("delete", f"/api/wyoming/listeners/{lid}", None),
             ("post", f"/api/wyoming/listeners/{lid}/start", None),
             ("post", f"/api/wyoming/listeners/{lid}/stop", None),
             ("post", f"/api/wyoming/listeners/{lid}/test", None)]
    for method, path, payload in calls:
        kw = {"headers": EVIL, **({"json": payload} if payload is not None else {})}
        r = await getattr(wy.client, method)(path, **kw)
        assert r.status_code == 403, (method, path)
    row = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()
    assert row["name"] == "Assist EN" and row["enabled"] is True and row["state"] == "listening"
    same = {"Origin": "http://127.0.0.1:9000"}
    assert (await wy.client.patch(f"/api/wyoming/listeners/{lid}", json={"name": "y"}, headers=same)).status_code \
        == 200


async def test_behind_the_access_password(wy_settings, make_harness):
    wy_settings.auth_trust_loopback = False
    wy_settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    import httpx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                                 base_url="http://192.168.1.50:9000") as lan:
        assert (await lan.get("/api/wyoming")).status_code == 401
        assert (await lan.post("/api/wyoming/listeners", json={"name": "x", "port": FROM})).status_code == 401
        auth = {"Authorization": "Basic " + base64.b64encode(f"u:{PASSWORD}".encode()).decode()}
        assert (await lan.get("/api/wyoming", headers=auth)).status_code == 200
    assert h.svc.wyoming_listeners.rows() == []


async def test_start_and_stop_persist(wy):
    lid = (await add(wy))["id"]
    r = await wy.client.post(f"/api/wyoming/listeners/{lid}/stop")
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["state"] == "off"
    assert wy.svc.wyoming_listeners.row(lid)["enabled"] is False
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", FROM)
    r = await wy.client.post(f"/api/wyoming/listeners/{lid}/start")
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["state"] == "listening"
    assert wy.svc.wyoming_listeners.row(lid)["enabled"] is True
    assert (await describe(FROM)).asr[0].name == "Assist EN"


async def test_listeners_come_back_after_a_restart(wy_settings, make_harness):
    h = await make_harness()
    lid = (await add(h))["id"]
    off = (await add(h, name="Off", port=FROM + 1, enabled=False))["id"]
    await h.svc.wyoming.stop()
    with pytest.raises(OSError):
        await asyncio.open_connection("127.0.0.1", FROM)
    h2 = await make_harness(settings_override=wy_settings)
    assert h2.svc.wyoming.state(lid) == ("listening", None) and h2.svc.wyoming.state(off) == ("off", None)


# ---------------------------------------------------------------- self-test
async def test_self_test_uses_no_worker(wy):
    lid = (await add(wy, language="ar", model="large-v3"))["id"]
    r = await wy.client.post(f"/api/wyoming/listeners/{lid}/test")
    assert r.status_code == 200
    out = r.json()
    assert out["info_ok"] is True and out["languages"] == ["ar"] and out["transcript_ok"] is True
    assert out["error"] is None and out["latency_ms"] >= 0
    assert wy.worker.calls == []
    recent = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()["recent"]
    assert recent[0]["outcome"] == "silent" and recent[0]["peer"] == "127.0.0.1" and recent[0]["chars"] == 0


async def test_self_test_409s(wy):
    lid = (await add(wy, enabled=False))["id"]
    r = await wy.client.post(f"/api/wyoming/listeners/{lid}/test")
    assert r.status_code == 409 and r.json()["code"] == "not_listening"
    # MT: a tts listener has an engine now (it listens even without its model); a stopped one is not_listening
    tts = await add(wy, name="Speak EN", port=FROM + 4, type="tts", engine="paradee", voice="af_heart",
                    enabled=False)
    assert tts["state"] == "off" and tts["vocabulary"] is False
    r = await wy.client.post(f"/api/wyoming/listeners/{tts['id']}/test")
    assert r.status_code == 409 and r.json()["code"] == "not_listening"


# ---------------------------------------------------------------- transcripts through the app + the ring
async def test_request_through_the_app_lands_in_recent_with_heard(wy):
    lid = (await add(wy))["id"]
    assert text_of(await ask(FROM, tone(1.5))) == "turn on the kitchen light"
    entry = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()["recent"][0]
    assert entry["heard"] == "turn on the kitchen light" and entry["chars"] == 25 and entry["outcome"] == "ok"
    assert entry["worker"] and entry["gpu"] is None and "text" not in entry and "allowed" not in entry
    assert jobs(wy) == []                                     # keep_in_history is off by default


async def test_recent_level_is_returned_by_the_overview_and_the_listener_route(wy):
    """#70: the `level` numbers reach the console through the real API (a key whitelist once dropped them)."""
    from test_farfield import speech_like
    lid = (await add(wy))["id"]
    quiet = (speech_like(2.0, -50.0, -75.0) * 32767).astype("<i2").tobytes()
    assert text_of(await ask(FROM, quiet)) == "turn on the kitchen light"
    one = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()["recent"][0]["level"]
    ov = (await wy.client.get("/api/wyoming")).json()["listeners"][0]["recent"][0]["level"]
    for lv in (one, ov):
        assert set(lv) == {"in_dbfs", "peak_dbfs", "noise_dbfs", "snr_db", "gain_db", "denoise_db", "reason",
                           "limited", "ms", "dropped"}
        assert lv["reason"] == "boost" and lv["gain_db"] > 15 and lv["in_dbfs"] < -45 and lv["ms"] >= 0
    await wy.client.put("/api/settings", json={"wyoming_enhance": False})
    await ask(FROM, quiet)
    off = (await wy.client.get(f"/api/wyoming/listeners/{lid}")).json()["recent"][0]["level"]
    assert off["reason"] == "off" and off["ms"] is None


async def test_overview_carries_the_farfield_switch(wy, monkeypatch):
    """Clean-up batch: GET /api/wyoming says what the listeners use now and where it came from."""
    ov = (await wy.client.get("/api/wyoming")).json()
    assert ov["farfield"] == {"enhance": True, "from": "default"}                    # env default on
    assert (await wy.client.put("/api/settings", json={"wyoming_enhance": False})).status_code == 200
    assert (await wy.client.get("/api/wyoming")).json()["farfield"] == {"enhance": False, "from": "saved"}
    assert (await wy.client.put("/api/settings", json={"wyoming_enhance": True})).status_code == 200
    assert (await wy.client.get("/api/wyoming")).json()["farfield"] == {"enhance": True, "from": "saved"}


async def test_farfield_env_off_shows_off_from_default_and_can_be_turned_on(wy):
    wy.svc.settings.wyoming_enhance = False
    wy.svc._farfield = None
    assert (await wy.client.get("/api/wyoming")).json()["farfield"] == {"enhance": False, "from": "default"}
    await wy.client.put("/api/settings", json={"wyoming_enhance": True})
    assert (await wy.client.get("/api/wyoming")).json()["farfield"] == {"enhance": True, "from": "saved"}


# ---------------------------------------------------------------- History
async def test_keep_in_history_creates_a_finished_job(wy, monkeypatch):
    await wy.client.put("/api/textmodel", json={"cleanup_auto": True})
    started = []
    monkeypatch.setattr(wy.svc.cleanup, "start_auto", lambda job_id: started.append(job_id))
    feed = wy.svc.broker.subscribe()
    await add(wy, keep_in_history=True)
    assert text_of(await ask(FROM, tone(1.5))) == "turn on the kitchen light"
    await wait_for(lambda: len(jobs(wy)) == 1)
    job = (await wy.client.get(f"/api/jobs/{jobs(wy)[0]['id']}")).json()
    assert job["status"] == "done" and job["source"] == "homeassistant" and job["progress"] == 1
    assert job["filename"].startswith("Home Assistant · Assist EN · ") and len(job["filename"].rsplit(" ", 1)[1]) == 8
    assert job["language"] == "en" and job["language_source"] == "chosen" and job["language_req"] == "en"
    assert job["audio_sec"] == pytest.approx(1.5) and job["audio_available"] is True and job["model"] == "turbo"
    assert job["finished_at"] and job["speed_x"] and job["worker_label"]
    assert [(s["start"], s["text"]) for s in job["segments"]] == [(0.0, "turn on the kitchen light")]
    assert job["segments"][0]["end"] == pytest.approx(1.5)
    path = wy.svc.db.one("SELECT audio_path FROM jobs WHERE id=?", (job["id"],))["audio_path"]
    assert path == os.path.join(wy.svc.uploads, f"{job['id']}.wav")
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16000, 24000)
    assert (await wy.client.get(f"/api/jobs/{job['id']}/audio")).status_code == 200
    # SSE feed + word index
    msgs = []
    while not feed.empty():
        msgs.append(feed.get_nowait())
    assert any(m.startswith("event: job\n") and job["id"] in m for m in msgs)
    await wait_for(lambda: wy.svc.db.one("SELECT COUNT(*) AS n FROM segments_fts WHERE job_id=?",
                                         (job["id"],))["n"] == 1)
    # Throughput leaves it out; "today" counts it; no completion hook ran
    stats = (await wy.client.get("/api/stats")).json()
    assert stats["throughput"]["window_jobs"] == 0 and stats["speed_series"] == []
    assert stats["today"]["jobs"] == 1 and wy.svc.store.median_speed() is None
    assert started == []


async def test_a_speech_to_text_listener_cannot_be_auto(wy):
    """#68: no `auto` on a speech-to-text listener any more (create or edit); the language is fixed."""
    r = await wy.client.post("/api/wyoming/listeners", json={"name": "Auto", "port": FROM, "language": "auto"})
    assert r.status_code == 422 and r.json()["code"] == "bad_language" and r.json()["field"] == "language"
    row = await add(wy, language="ar")
    r = await wy.client.patch(f"/api/wyoming/listeners/{row['id']}", json={"language": "auto"})
    assert r.status_code == 422 and r.json()["code"] == "bad_language"


async def test_history_off_silent_and_errors_store_nothing(wy):
    await add(wy, name="Off", port=FROM)
    await add(wy, name="Kept", port=FROM + 1, keep_in_history=True)
    assert text_of(await ask(FROM, tone(1.0))) == "turn on the kitchen light"
    assert text_of(await ask(FROM + 1, silence(1.5))) == ""
    wy.worker.fail = "worker exploded"
    assert error_code(await ask(FROM + 1, tone(1.0))) == "error"
    await asyncio.sleep(0.2)
    assert jobs(wy) == [] and not [f for f in os.listdir(wy.svc.uploads) if f.endswith(".wav")]


async def test_history_write_failure_removes_the_wav(wy, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    await add(wy, keep_in_history=True)

    def boom(**kw):
        raise RuntimeError(f"disk said no to {kw.get('text')}")

    monkeypatch.setattr(wy.svc.store, "create_finished", boom)
    assert text_of(await ask(FROM, tone(1.0))) == "turn on the kitchen light"
    await asyncio.sleep(0.2)
    assert jobs(wy) == [] and not [f for f in os.listdir(wy.svc.uploads) if f.endswith(".wav")]
    lines = [r.getMessage() for r in caplog.records if "History" in r.getMessage()]
    assert lines and "RuntimeError" in lines[0]
    assert not any("kitchen" in r.getMessage() for r in caplog.records)


async def test_no_history_job_while_a_clear_is_deleting(wy, monkeypatch):
    """W2: an utterance that arrives while Clear all history is deleting writes nothing (no WAV, no row)."""
    await add(wy, keep_in_history=True)
    monkeypatch.setattr(type(wy.svc.history), "deleting", property(lambda _self: True))
    assert text_of(await ask(FROM, tone(1.0))) == "turn on the kitchen light"
    await asyncio.sleep(0.2)
    assert jobs(wy) == [] and not [f for f in os.listdir(wy.svc.uploads) if f.endswith(".wav")]


async def test_a_clear_that_starts_during_the_wav_write_removes_it(wy, monkeypatch):
    """W2: the guard is re-checked after the WAV is written; a clear that began meanwhile leaves no file behind."""
    import whisper_app.services as services_mod
    await add(wy, keep_in_history=True)
    state = {"deleting": False}
    monkeypatch.setattr(type(wy.svc.history), "deleting", property(lambda _self: state["deleting"]))
    real = services_mod._write_wav16k
    written = []

    def write_then_clear(path, pcm):
        real(path, pcm)
        written.append(path)
        state["deleting"] = True

    monkeypatch.setattr(services_mod, "_write_wav16k", write_then_clear)
    assert text_of(await ask(FROM, tone(1.0))) == "turn on the kitchen light"
    await wait_for(lambda: written)
    await asyncio.sleep(0.2)
    assert jobs(wy) == [] and not os.path.exists(written[0])


async def test_a_cancelled_wav_write_leaves_no_file(wy, monkeypatch):
    """N1: the History hook cancelled while its WAV is being written removes the partial file and re-raises."""
    import threading
    from datetime import datetime, timezone

    import whisper_app.services as services_mod
    from whisper_app.wyoming_server import ListenerConfig

    started, release = threading.Event(), threading.Event()
    paths = []

    def slow_write(path, pcm):
        with open(path, "wb") as f:
            f.write(b"RIFF partial")
        paths.append(path)
        started.set()
        release.wait(5)

    monkeypatch.setattr(services_mod, "_write_wav16k", slow_write)
    row = await add(wy, keep_in_history=True)
    cfg = ListenerConfig.from_row(wy.svc.wyoming_listeners.row(row["id"]))

    class Result:
        silent, text, model, language, worker_id, worker_name, latency_ms = False, "x", "turbo", "en", None, None, 5

    class Rec:
        result, pcm, at, language_req = Result(), np.zeros(16000, np.float32), datetime.now(timezone.utc), "en"

    task = asyncio.create_task(wy.svc.store_utterance_job(cfg, Rec()))
    await wait_for(started.is_set)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await wait_for(lambda: not os.path.exists(paths[0]))
    assert jobs(wy) == []


async def test_logs_never_carry_transcript_text(wy, caplog):
    caplog.set_level(logging.DEBUG)
    phrase = "zq-porch-lights-9917"
    wy.worker.segments = [{"start": 0.0, "end": 1.0, "text": phrase}]
    await add(wy, name="EN", port=FROM, keep_in_history=True)
    await add(wy, name="AR", port=FROM + 1, language="ar", keep_in_history=True)
    for port in (FROM, FROM + 1):
        assert text_of(await ask(port, tone(1.0))) == phrase
    await wait_for(lambda: len(jobs(wy)) == 2)
    await wy.client.get("/api/wyoming")
    assert caplog.records and not any(phrase in r.getMessage() for r in caplog.records)
    assert not any(phrase in str(r.args) for r in caplog.records if r.args)


# ---------------------------------------------------------------- startup warning, publish override
def test_startup_warns_for_a_lan_bind(wy_settings, caplog):
    wy_settings.wyoming_bind = "192.168.1.50"
    create_app(wy_settings, start_background=False)
    assert any("Wyoming listeners are published on 192.168.1.50" in r.getMessage() for r in caplog.records)
    caplog.clear()
    for bind in ("127.0.0.1", "[::1]", "::1", "localhost"):          # N4: brackets are stripped
        caplog.clear()
        wy_settings.wyoming_bind = bind
        create_app(wy_settings, start_background=False)
        assert not any("Wyoming" in r.getMessage() for r in caplog.records), bind


def _override_text() -> str:
    here = Path(__file__).resolve()
    for root in (here.parents[1], here.parents[2]):           # the image (/app) or the checkout
        p = root / "deploy" / "compose.wyoming.yml"
        if p.is_file():
            return p.read_text()
    pytest.fail("deploy/compose.wyoming.yml not found (app/Dockerfile copies it into the image)")


def test_compose_override_publishes_only_the_range():
    """W1: the override publishes the range and hands the container the same WYOMING_BIND / WYOMING_PORTS (compose
    reads the shell first, then .env; env_file alone would give the container only .env) plus WYOMING_PUBLISHED."""
    text = _override_text()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert lines == ["x-wyoming: &wyoming", "ports:",
                     "- ${WYOMING_BIND:-127.0.0.1}:${WYOMING_PORTS:-10310-10319}:${WYOMING_PORTS:-10310-10319}",
                     # P10 MP: the LM Studio proxy's one port, on the same bind
                     "- ${WYOMING_BIND:-127.0.0.1}:${LM_PROXY_PORT:-10320}:${LM_PROXY_PORT:-10320}",
                     "environment:",
                     'WYOMING_BIND: "${WYOMING_BIND:-127.0.0.1}"',
                     'WYOMING_PORTS: "${WYOMING_PORTS:-10310-10319}"',
                     'WYOMING_PUBLISHED: "1"',
                     'APP_HOST_PORT: "${APP_HOST_PORT:-9000}"',
                     'LM_PROXY_PORT: "${LM_PROXY_PORT:-10320}"',
                     "services:", "app: *wyoming", "app-dev: *wyoming"]
    # 9000 only as APP_HOST_PORT's default (the reserved-port list), never published here
    assert [ln for ln in lines if "9000" in ln] == ['APP_HOST_PORT: "${APP_HOST_PORT:-9000}"']
    assert "APP_BIND" not in "\n".join(lines) and "container_name" not in text
    # the comment says how to recover when the override stops the app (busy port / value compose rejects)
    assert "without this" in text and "remove the COMPOSE_FILE line from .env to recover" in text
