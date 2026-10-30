"""Paradee companion: a fake Paradee (no model, no network) through the real FastAPI app; one gated real-model test
(PARADEE_REAL=1 with the pinned files in PARADEE_REAL_DIR)."""
import hashlib
import json
import logging
import os
import sys

import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

SENTINEL = "purple-elephant-sentinel-7731"


class FakeParadee:
    instances = []

    def __init__(self, model_path=None, config_path=None, threads=1):
        self.model_path, self.config_path, self.threads = model_path, config_path, threads
        self.phonemized, self.calls = [], []
        FakeParadee.instances.append(self)

    def phonemize(self, text, voice="af_heart"):
        self.phonemized.append(voice)
        return "rˈɛdi"

    def __call__(self, text, speed=1.0, voice="af_heart"):
        self.calls.append((len(text), speed, voice))
        if "boom" in text:
            raise RuntimeError(f"failed on {text}")
        return np.full(2400, 0.5, dtype=np.float32)          # 0.1 s


def _write_model(root, *, onnx=b"onnx-bytes", config=b'{"vocab": {}}', marker=True):
    d = root / server.MODEL_ID
    (d / "onnx").mkdir(parents=True)
    (d / "onnx" / "paradee_int8.onnx").write_bytes(onnx)
    (d / "config.json").write_bytes(config)
    files = [{"name": "onnx/paradee_int8.onnx", "sha256": hashlib.sha256(onnx).hexdigest()},
             {"name": "config.json", "sha256": hashlib.sha256(config).hexdigest()}]
    if marker:
        (d / server.MARKER).write_text(json.dumps({"model_id": server.MODEL_ID, "revision": server.REVISION,
                                                    "files": files}))
    return d, files


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PARADEE_MODELS_ROOT", str(tmp_path))
    monkeypatch.setenv("PARADEE_THREADS", "4")
    monkeypatch.setattr(server, "_factory", lambda: FakeParadee)
    FakeParadee.instances.clear()
    server.STATE = server.State()
    return tmp_path


def pin_to(monkeypatch, files):
    monkeypatch.setattr(server, "PINNED", {f["name"]: f["sha256"] for f in files})


def test_health_before_load(env):
    with TestClient(server.app) as c:
        h = c.get("/health").json()
    assert h["loaded"] is False and h["model_id"] == "paradee-8m-v1.2" and h["threads"] == 4
    assert h["revision"] == server.REVISION and h["voices"] == ["af_heart", "am_puck", "bm_fable", "bf_isabella"]


def test_load_checks_hashes_and_warms_both_g2p(env, monkeypatch):
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": str(d), "files": files})
        assert r.status_code == 200 and r.json()["loaded"] is True and isinstance(r.json()["warm_ms"], int)
        assert c.get("/health").json()["loaded"] is True
    m = FakeParadee.instances[-1]
    assert m.threads == 4 and m.model_path.endswith("onnx/paradee_int8.onnx") and m.config_path.endswith(
        "config.json")
    assert m.phonemized == ["af_heart", "bf_isabella"]


def test_load_refuses_a_changed_file(env, monkeypatch):
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    (d / "config.json").write_bytes(b"tampered")
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": str(d), "files": files})
        assert r.status_code == 409 and r.json() == {"error": "hash_mismatch"}
        assert c.get("/health").json()["loaded"] is False


@pytest.mark.parametrize("bad", ["other", "pinned", "outside"])
def test_load_refuses_other_files_and_folders(env, monkeypatch, tmp_path_factory, bad):
    d, files = _write_model(env, marker=False)
    if bad == "other":
        pin_to(monkeypatch, files)
        files = files + [{"name": "extra.bin", "sha256": "0" * 64}]
    elif bad == "pinned":                      # the real pins: the fake files do not match them
        pass
    else:
        pin_to(monkeypatch, files)
        d = tmp_path_factory.mktemp("elsewhere")
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": str(d), "files": files})
    assert r.status_code == 422 and r.json()["error"] in ("bad_files", "bad_dir")


def test_autoload_from_the_verified_marker(env, monkeypatch):
    _d, files = _write_model(env)
    pin_to(monkeypatch, files)
    with TestClient(server.app) as c:
        for _ in range(200):
            if c.get("/health").json()["loaded"]:
                break
            import time
            time.sleep(0.01)
        assert c.get("/health").json()["loaded"] is True


def test_no_marker_no_autoload(env, monkeypatch):
    _d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    with TestClient(server.app) as c:
        assert c.get("/health").json()["loaded"] is False


def test_same_files_are_not_loaded_twice(env, monkeypatch):
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    with TestClient(server.app) as c:
        first = c.post("/load", json={"dir": str(d), "files": files}).json()
        again = c.post("/load", json={"dir": str(d), "files": files}).json()
        assert first["reused"] is False and again == {"loaded": True, "warm_ms": first["warm_ms"], "reused": True}
        assert len(FakeParadee.instances) == 1
        c.post("/unload")                                           # unloaded -> the next /load loads again
        assert c.post("/load", json={"dir": str(d), "files": files}).json()["reused"] is False
    assert len(FakeParadee.instances) == 2


def test_a_load_in_progress_is_waited_for_not_repeated(env, monkeypatch):
    import asyncio
    import time as _time
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)

    class Slow(FakeParadee):
        def __init__(self, *a, **kw):
            _time.sleep(0.2)                                        # runs in a worker thread (to_thread)
            super().__init__(*a, **kw)
    monkeypatch.setattr(server, "_factory", lambda: Slow)

    async def both():
        return await asyncio.gather(server.load(str(d), files), server.load(str(d), files))
    a, b = asyncio.run(both())
    assert len(FakeParadee.instances) == 1 and sorted([a["reused"], b["reused"]]) == [False, True]


def test_no_slot_within_the_queue_wait_is_503_busy(env, monkeypatch):
    import asyncio
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    monkeypatch.setattr(server, "QUEUE_WAIT_SEC", 0.3)
    monkeypatch.setattr(server, "QUEUE_POLL_SEC", 0.05)
    with TestClient(server.app) as c:
        assert c.post("/load", json={"dir": str(d), "files": files}).status_code == 200
        server.STATE.sem = asyncio.Semaphore(0)                     # both slots taken
        r = c.post("/synthesize", json={"text": f"Hi {SENTINEL}."})
    assert r.status_code == 503 and r.json() == {"error": "busy"} and FakeParadee.instances[-1].calls == []


def test_a_waiting_request_whose_client_left_gives_up(env, monkeypatch):
    import asyncio
    monkeypatch.setattr(server, "QUEUE_WAIT_SEC", 30)
    monkeypatch.setattr(server, "QUEUE_POLL_SEC", 0.05)

    class Gone:
        async def is_disconnected(self):
            return True

    async def run():
        server.STATE.sem = asyncio.Semaphore(0)
        t0 = asyncio.get_running_loop().time()
        out = await server._slot(Gone())
        return out, asyncio.get_running_loop().time() - t0
    out, took = asyncio.run(run())
    assert out == "gone" and took < 1


def test_a_free_slot_is_released_after_synthesis(loaded):
    for _ in range(server.MAX_CONCURRENT + 2):                      # would 503 if a slot leaked
        assert loaded.post("/synthesize", json={"text": "hi"}).status_code == 200
    assert loaded.post("/synthesize", json={"text": "boom"}).status_code == 500
    assert loaded.post("/synthesize", json={"text": "hi"}).status_code == 200


@pytest.fixture
def loaded(env, monkeypatch):
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    with TestClient(server.app) as c:
        assert c.post("/load", json={"dir": str(d), "files": files}).status_code == 200
        yield c


def test_synthesize_returns_l16_pcm(loaded):
    r = loaded.post("/synthesize", json={"text": "One. Two! Three?", "voice": "bm_fable"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/L16")
    assert "rate=24000" in r.headers["content-type"] and r.headers["X-Parts"] == "3"
    assert int(r.headers["X-Gen-Ms"]) >= 0 and len(r.content) == 4800       # 2400 samples, s16
    assert np.frombuffer(r.content, "<i2")[0] == int(0.5 * 32767)
    assert FakeParadee.instances[-1].calls[-1][2] == "bm_fable"


@pytest.mark.parametrize("body,code", [({"text": "hi", "voice": "xx"}, "unknown_voice"),
                                       ({"text": "   "}, "empty_text"), ({"text": "x" * 2001}, "text_too_long"),
                                       ({"text": "hi", "speed": 9}, "bad_speed"), ({"voice": "af_heart"}, "bad_request")])
def test_synthesize_refusals(loaded, body, code):
    r = loaded.post("/synthesize", json=body)
    assert r.status_code == 422 and r.json() == {"error": code}


def test_synthesize_before_load_is_409(env):
    with TestClient(server.app) as c:
        r = c.post("/synthesize", json={"text": "hi"})
    assert r.status_code == 409 and r.json() == {"error": "not_loaded"}


def test_unload(loaded):
    assert loaded.post("/unload").json() == {"loaded": False, "was_loaded": True}
    assert loaded.post("/synthesize", json={"text": "hi"}).status_code == 409


def test_text_is_never_logged_or_echoed(loaded, caplog):
    caplog.set_level(logging.DEBUG)
    ok = loaded.post("/synthesize", json={"text": f"Say {SENTINEL} now."})
    bad = loaded.post("/synthesize", json={"text": f"boom {SENTINEL}"})
    invalid = loaded.post("/synthesize", json={"text": SENTINEL, "speed": "fast"})
    assert ok.status_code == 200 and bad.status_code == 500 and invalid.status_code == 422
    for r in (bad, invalid):
        assert SENTINEL not in r.text
    assert SENTINEL not in caplog.text
    assert "RuntimeError" in caplog.text


@pytest.mark.skipif(os.environ.get("PARADEE_REAL") != "1", reason="PARADEE_REAL=1 + PARADEE_REAL_DIR (real model)")
def test_real_model(monkeypatch):
    """With the pinned files (e.g. the tts-models volume mounted read-only): real load, real speech."""
    real_dir = os.environ.get("PARADEE_REAL_DIR", f"/tts-models/{server.MODEL_ID}")
    monkeypatch.setenv("PARADEE_MODELS_ROOT", os.path.dirname(real_dir))
    server.STATE = server.State()
    files = [{"name": k, "sha256": v} for k, v in server.PINNED.items()]
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": real_dir, "files": files})
        assert r.status_code == 200, r.text
        for voice in server.VOICES:
            s = c.post("/synthesize", json={"text": "The kitchen light is on.", "voice": voice})
            assert s.status_code == 200 and len(s.content) > 24000 * 2 * 0.5      # > 0.5 s of audio
