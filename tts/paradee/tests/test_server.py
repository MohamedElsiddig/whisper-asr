"""Paradee companion (and Supertonic 3, see the end): a fake Paradee (no model, no network) through the real FastAPI app; one gated real-model test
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
    server.ST_STATE = server.State(1)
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


# ---------------------------------------------------------------- Supertonic 3 (Arabic, stage S2)

AR = "الطقس اليوم مشمس. درجة الحرارة ثلاث وعشرون."


class FakeProcessor:
    def validate_text(self, text):
        bad = sorted({c for c in text if c in "😀✓"})
        return not bad, bad


class FakeEngine:
    sample_rate = 44100

    def __init__(self):
        self.text_processor, self.rng, self.calls, self.noise = FakeProcessor(), None, [], []

    def __call__(self, texts, style, steps, speed, lang):
        assert len(texts[0]) <= server.SUPERTONIC_MAX_PART, "part too long for the model"
        self.calls.append((texts, style, steps, speed, lang))
        self.noise.append(float(self.rng.randn(1)[0]))
        return np.full((1, 4410), 0.5, dtype=np.float32), np.array([0.1])      # 0.1 s at 44.1 kHz


class FakeFactory:
    builds = []

    def __call__(self, directory, so):
        self.builds.append((directory, so))
        self.engine = FakeEngine()
        FakeFactory.last = self.engine
        return self.engine, "style-F1"


def _write_supertonic(root, marker=True):
    d = root / server.SUPERTONIC_ID
    files = []
    for name in server.SUPERTONIC_PINNED:
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        data = f"fake {name}".encode()
        p.write_bytes(data)
        files.append({"name": name, "sha256": hashlib.sha256(data).hexdigest()})
    if marker:
        (d / server.MARKER).write_text(json.dumps({"model_id": server.SUPERTONIC_ID,
                                                    "revision": server.SUPERTONIC_REVISION, "files": files}))
    return d, files


@pytest.fixture
def st_env(env, monkeypatch):
    FakeFactory.builds.clear()
    monkeypatch.setattr(server, "_supertonic_factory", lambda: FakeFactory())
    monkeypatch.delenv("SUPERTONIC_THREADS", raising=False)
    return env


def _pin_st(monkeypatch, files):
    monkeypatch.setattr(server, "SUPERTONIC_PINNED", {f["name"]: f["sha256"] for f in files})


@pytest.fixture
def st_loaded(st_env, monkeypatch):
    d, files = _write_supertonic(st_env, marker=False)
    _pin_st(monkeypatch, files)
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": str(d), "files": files, "model": "supertonic"})
        assert r.status_code == 200, r.text
        FakeFactory.last.calls.clear()            # the load's warm-up sentence is not part of the tests
        FakeFactory.last.noise.clear()
        yield c


def test_supertonic_pins_are_the_eighteen_pinned_files():
    assert len(server.SUPERTONIC_PINNED) == 18 and len(server.SUPERTONIC_REVISION) == 40
    assert all(len(v) == 64 for v in server.SUPERTONIC_PINNED.values())
    assert sorted(f for f in server.SUPERTONIC_PINNED if f.startswith("voice_styles/")) == sorted(
        f"voice_styles/{g}{i}.json" for g in "FM" for i in range(1, 6))


def test_resample_keeps_the_peak_bin_and_the_length():
    for n in (44100, 30001, 4410):
        t = np.arange(n) / 44100
        y = server.resample(np.sin(2 * np.pi * 1000 * t).astype(np.float32), 44100, 24000)
        assert len(y) == round(n * 24000 / 44100) and y.dtype == np.float32
        spec = np.abs(np.fft.rfft(y))
        assert abs(int(np.argmax(spec)) * 24000 / len(y) - 1000) < 24000 / len(y) + 1e-6     # within one bin
        assert 0.9 < np.abs(y[100:-100]).max() < 1.1                                            # amplitude kept
    same = np.arange(10, dtype=np.float32)
    assert server.resample(same, 24000, 24000) is same or np.array_equal(server.resample(same, 24000), same)


def test_session_options_threads_and_spinning_off():
    so = server.session_options(2)
    assert so.intra_op_num_threads == 2 and so.inter_op_num_threads == 1
    assert so.get_session_config_entry("session.intra_op.allow_spinning") == "0"
    assert so.get_session_config_entry("session.inter_op.allow_spinning") == "0"


@pytest.mark.parametrize("env_value,expected", [(None, 2), ("0", 1), ("-3", 1), ("4", 4), ("99", 8), ("abc", 2)])
def test_supertonic_threads_are_clamped(monkeypatch, env_value, expected):
    monkeypatch.delenv("SUPERTONIC_THREADS", raising=False)
    if env_value is not None:
        monkeypatch.setenv("SUPERTONIC_THREADS", env_value)
    assert server._supertonic_threads() == expected


def test_the_built_session_gets_our_options(st_env, monkeypatch):
    monkeypatch.setenv("SUPERTONIC_THREADS", "3")
    d, files = _write_supertonic(st_env, marker=False)
    _pin_st(monkeypatch, files)
    with TestClient(server.app) as c:
        assert c.post("/load", json={"dir": str(d), "files": files, "model": "supertonic"}).status_code == 200
        assert c.get("/health").json()["supertonic"]["threads"] == 3
    directory, so = FakeFactory.builds[-1]
    assert directory == str(d) and so.intra_op_num_threads == 3 and so.inter_op_num_threads == 1
    assert so.get_session_config_entry("session.intra_op.allow_spinning") == "0"


def test_old_requests_still_mean_paradee(loaded, st_env):
    h = loaded.get("/health").json()
    assert h["loaded"] is True and h["model_id"] == "paradee-8m-v1.2" and h["models"] == ["paradee", "supertonic"]
    assert h["supertonic"]["loaded"] is False and h["supertonic"]["voices"] == ["F1"]
    r = loaded.post("/synthesize", json={"text": "hi", "voice": "bm_fable"})        # no "model"
    assert r.status_code == 200 and FakeParadee.instances[-1].calls[-1][2] == "bm_fable"
    assert FakeFactory.builds == []
    assert loaded.post("/unload").json() == {"loaded": False, "was_loaded": True}      # no body = Paradee
    assert loaded.post("/synthesize", json={"text": "hi", "model": "supertonic"}).status_code == 409


def test_unknown_model_is_refused(loaded):
    assert loaded.post("/synthesize", json={"text": "hi", "model": "nope"}).json() == {"error": "unknown_model"}
    assert loaded.post("/unload", json={"model": "nope"}).status_code == 422
    r = loaded.post("/load", json={"dir": "/x", "files": [], "model": "nope"})
    assert r.status_code == 422 and r.json() == {"error": "unknown_model"}


def test_supertonic_load_checks_the_hashes_and_the_file_set(st_env, monkeypatch):
    d, files = _write_supertonic(st_env, marker=False)
    _pin_st(monkeypatch, files)
    (d / "onnx" / "vocoder.onnx").write_bytes(b"tampered")
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": str(d), "files": files, "model": "supertonic"})
        assert r.status_code == 409 and r.json() == {"error": "hash_mismatch"}
        r = c.post("/load", json={"dir": str(d), "files": files[:-1], "model": "supertonic"})
        assert r.status_code == 422 and r.json() == {"error": "bad_files"}
        # Paradee's file set is refused for the Supertonic model and the other way round
        pf = [{"name": k, "sha256": v} for k, v in server.PINNED.items()]
        assert c.post("/load", json={"dir": str(d), "files": pf, "model": "supertonic"}).status_code == 422
    assert FakeFactory.builds == []


def test_supertonic_autoloads_from_the_marker_and_both_models_are_independent(st_env, monkeypatch):
    d, files = _write_supertonic(st_env)
    _pin_st(monkeypatch, files)
    with TestClient(server.app) as c:
        for _ in range(300):
            if c.get("/health").json()["supertonic"]["loaded"]:
                break
            import time
            time.sleep(0.01)
        h = c.get("/health").json()
        assert h["supertonic"]["loaded"] is True and h["loaded"] is False          # no Paradee marker
        again = c.post("/load", json={"dir": str(d), "files": files, "model": "supertonic"}).json()
        assert again["reused"] is True and len(FakeFactory.builds) == 1
        assert c.post("/unload", json={"model": "supertonic"}).json() == {"loaded": False, "was_loaded": True}
        assert c.get("/health").json()["supertonic"]["loaded"] is False


def test_supertonic_synthesis_contract(st_loaded):
    r = st_loaded.post("/synthesize", json={"text": AR, "model": "supertonic"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/L16")
    assert "rate=24000" in r.headers["content-type"] and r.headers["X-Parts"] == "2"
    # 2 parts x 0.1 s + 0.2 s pause, at 24 kHz, s16
    assert len(r.content) == (2 * 2400 + 4800) * 2
    pcm = np.frombuffer(r.content, "<i2")
    assert pcm[100] > 10000 and pcm[2400 + 100] == 0 and pcm[2400 + 4800 + 100] > 10000
    e = FakeFactory.last
    assert [c[2:] for c in e.calls] == [(8, 1.05, "ar")] * 2 and e.calls[0][1] == "style-F1"


def test_supertonic_seed_is_per_call_and_touches_no_global_state(st_loaded):
    before = np.random.get_state()[1].copy()
    a = st_loaded.post("/synthesize", json={"text": AR, "model": "supertonic"})
    b = st_loaded.post("/synthesize", json={"text": AR, "model": "supertonic"})
    assert a.content == b.content
    first = float(np.random.RandomState(424242).randn(1)[0])
    assert FakeFactory.last.noise == [first] * 4                      # every part, every request: a fresh seed
    assert np.array_equal(np.random.get_state()[1], before)


def test_supertonic_voice_speed_and_text_checks(st_loaded):
    def post(**kw):
        return st_loaded.post("/synthesize", json={"text": "مرحبا.", "model": "supertonic", **kw})
    assert post(voice="F1", speed=1.5).status_code == 200 and FakeFactory.last.calls[-1][3] == 1.5
    assert post(voice="M1").json() == {"error": "unknown_voice"}          # female only
    assert post(voice="af_heart").json() == {"error": "unknown_voice"}
    assert post(speed=0.6).json() == {"error": "bad_speed"}
    assert post(speed=2.5).json() == {"error": "bad_speed"}
    assert st_loaded.post("/synthesize", json={"text": " ", "model": "supertonic"}).json() == {"error": "empty_text"}
    assert st_loaded.post("/synthesize", json={"text": "ا" * 2001, "model": "supertonic"}).status_code == 422


def test_supertonic_drops_rejected_characters_and_logs_only_the_count(st_loaded, caplog):
    caplog.set_level(logging.DEBUG)
    r = st_loaded.post("/synthesize", json={"text": f"مرحبا 😀✓ {SENTINEL}.", "model": "supertonic"})
    assert r.status_code == 200
    sent = FakeFactory.last.calls[-1][0][0]
    assert "😀" not in sent and "✓" not in sent and SENTINEL in sent
    assert "dropped 2 unsupported characters" in caplog.text
    assert SENTINEL not in caplog.text and "😀" not in caplog.text
    only = st_loaded.post("/synthesize", json={"text": "😀✓", "model": "supertonic"})
    assert only.status_code == 422 and only.json() == {"error": "empty_text"}


def test_supertonic_has_its_own_semaphore_of_one(st_loaded, loaded_paradee_too):
    assert server.ST_STATE.sem is not server.STATE.sem and server.ST_STATE.sem._value == 1
    assert server.STATE.sem._value == server.MAX_CONCURRENT
    for _ in range(3):                                        # a leaked slot would 503 the next one
        assert st_loaded.post("/synthesize", json={"text": "مرحبا.", "model": "supertonic"}).status_code == 200
    assert server.ST_STATE.sem._value == 1


@pytest.fixture
def loaded_paradee_too(st_loaded, env, monkeypatch):
    d, files = _write_model(env, marker=False)
    pin_to(monkeypatch, files)
    assert st_loaded.post("/load", json={"dir": str(d), "files": files}).status_code == 200


def test_supertonic_busy_does_not_block_paradee(st_loaded, loaded_paradee_too, monkeypatch):
    import asyncio
    monkeypatch.setattr(server, "QUEUE_WAIT_SEC", 0.2)
    monkeypatch.setattr(server, "QUEUE_POLL_SEC", 0.05)
    server.ST_STATE.sem = asyncio.Semaphore(0)                # Arabic slot taken
    ar = st_loaded.post("/synthesize", json={"text": "مرحبا.", "model": "supertonic"})
    en = st_loaded.post("/synthesize", json={"text": "hi"})
    assert ar.status_code == 503 and ar.json() == {"error": "busy"} and en.status_code == 200


def test_supertonic_failure_is_not_echoed(st_loaded, caplog, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError(f"failed on {SENTINEL}")
    monkeypatch.setattr(FakeFactory.last, "__class__", type("E", (FakeEngine,), {"__call__": boom}))
    caplog.set_level(logging.DEBUG)
    r = st_loaded.post("/synthesize", json={"text": f"مرحبا {SENTINEL}.", "model": "supertonic"})
    assert r.status_code == 500 and SENTINEL not in r.text and SENTINEL not in caplog.text
    assert "RuntimeError" in caplog.text


def test_telemetry_is_disabled_at_import_time():
    import importlib
    import onnxruntime
    calls = []
    orig = onnxruntime.disable_telemetry_events
    onnxruntime.disable_telemetry_events = lambda: calls.append(1)
    try:
        importlib.reload(server)
    finally:
        onnxruntime.disable_telemetry_events = orig
    assert calls == [1]


def test_a_long_unpunctuated_text_is_cut_at_whitespace(st_loaded):
    text = " ".join(["كلمة"] * 250)                                  # ~1250 characters, no punctuation
    r = st_loaded.post("/synthesize", json={"text": text[:1999], "model": "supertonic"})
    assert r.status_code == 200
    sent = [c[0][0] for c in FakeFactory.last.calls]
    assert len(sent) >= 5 and all(len(p) <= server.SUPERTONIC_MAX_PART for p in sent)
    assert " ".join(sent).split() == text[:1999].split()[:len(" ".join(sent).split())]
    assert int(r.headers["X-Parts"]) == len(sent)
    assert len(r.content) == (len(sent) * 2400 + (len(sent) - 1) * 4800) * 2        # 0.2 s pause kept


def test_split_long_cuts_a_huge_word_hard():
    out = server.split_long(["x" * 700, "short"], 280)
    assert [len(p) for p in out] == [280, 280, 140, 5]


def test_emoji_or_punctuation_only_is_empty_text(st_loaded):
    for t in ("😀😀", "...", "😀 !؟", "✓"):
        r = st_loaded.post("/synthesize", json={"text": t, "model": "supertonic"})
        assert r.status_code == 422 and r.json() == {"error": "empty_text"}, t
    assert FakeFactory.last.calls == []


def test_the_sdk_noise_source_still_matches_the_override():
    import hashlib
    import inspect
    from supertonic.core import Supertonic
    src = inspect.getsource(Supertonic.sample_noisy_latent)
    assert hashlib.sha256(src.encode()).hexdigest() == server.SUPERTONIC_NOISE_SRC_SHA256


def test_a_changed_sdk_noise_source_refuses_to_load(monkeypatch):
    monkeypatch.setattr(server, "SUPERTONIC_NOISE_SRC_SHA256", "0" * 64)
    with pytest.raises(RuntimeError):
        server._supertonic_factory()("/nonexistent", None)


def test_two_syntheses_never_share_the_engine_rng(st_loaded):
    import threading
    import time as _t
    voice = server.ST_STATE.model
    state = {"in": 0, "max": 0}
    orig = voice.engine.__call__ if False else None
    cls = type(voice.engine)
    base = cls.__call__

    def slow(self, *a, **k):
        state["in"] += 1
        state["max"] = max(state["max"], state["in"])
        _t.sleep(0.05)
        try:
            return base(self, *a, **k)
        finally:
            state["in"] -= 1
    cls.__call__ = slow
    try:
        ts = [threading.Thread(target=voice.synth, args=(["مرحبا."], 1.05)) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        cls.__call__ = base
    assert state["max"] == 1


def test_no_network_during_supertonic_use(st_loaded, monkeypatch):
    import socket

    def deny(*a, **k):
        raise AssertionError("network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    assert st_loaded.post("/synthesize", json={"text": AR, "model": "supertonic"}).status_code == 200
    assert st_loaded.get("/health").status_code == 200


@pytest.mark.skipif(os.environ.get("SUPERTONIC_REAL") != "1", reason="SUPERTONIC_REAL=1 + SUPERTONIC_REAL_DIR")
def test_real_supertonic(monkeypatch):
    """With the pinned weights mounted (a throwaway volume): real load, real Arabic speech, no network."""
    real_dir = os.environ.get("SUPERTONIC_REAL_DIR", f"/tts-models/{server.SUPERTONIC_ID}")
    monkeypatch.setenv("PARADEE_MODELS_ROOT", os.path.dirname(real_dir))
    server.ST_STATE = server.State(1)
    files = [{"name": k, "sha256": v} for k, v in server.SUPERTONIC_PINNED.items()]
    with TestClient(server.app) as c:
        r = c.post("/load", json={"dir": real_dir, "files": files, "model": "supertonic"})
        assert r.status_code == 200, r.text
        s = c.post("/synthesize", json={"text": AR, "model": "supertonic"})
        assert s.status_code == 200 and len(s.content) > 24000 * 2 * 1.0
