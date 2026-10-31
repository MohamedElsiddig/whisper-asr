"""MI S2 (#64n–p): `GET/PUT /api/workers/{id}/idle`, the health loop's legacy-only push and Live's keep-warm floor.

Two kinds of worker, fakes only:
- **worker mode**: `IdleCuda`, our CUDA worker over `httpx.MockTransport` — `/health` carries the per-kind `idle`
  block and `POST /config` takes the per-kind keys, `whisper_floor_min` and the legacy alias, as
  worker/cuda/idletimers.py does (validation all-or-nothing, 400 `invalid_idle`, 500 `idle_not_saved`).
- **legacy mode**: the suite's `FakeWorker` (the builtin native worker): only a top-level `idle_unload_min`.
"""
import json

import httpx
import pytest

from conftest import FakeWorker
from test_workers import CUDA_MODELS, FakeSTT, add_remote
from whisper_app.live import WARM_MIN
from whisper_app.services import IDLE_OPTIONS
from whisper_app.worker_client import OpenAICompatWorker, WorkerStatusError, WorkerTtsError, idle_block

KEYS = {"whisper_idle_unload_min": "whisper", "text_idle_unload_min": "text", "tts_idle_unload_min": "tts"}


def _idle_value(v, legacy=False) -> bool:
    if isinstance(v, bool):
        return False
    if v == "never":
        return not legacy
    if legacy:
        return isinstance(v, (int, float)) and 0 <= v <= 1440
    return isinstance(v, int) and 1 <= v <= 1440


class IdleCuda(FakeSTT):
    """Our CUDA worker after MI S1: the `idle` block in `/health`, the per-kind `POST /config`, the TTS block
    with `speaking`, and `POST /tts/unload?if_idle=1`. `v1=False` makes it a CUDA worker from before MI."""

    def __init__(self, v1=True, tts_supported=True, text_supported=True):
        super().__init__(device="cuda", models=[dict(m) for m in CUDA_MODELS])
        self.v1 = v1
        self.minutes = {"whisper": 5, "text": 5, "tts": 30}
        self.supported = {"whisper": True, "text": text_supported, "tts": tts_supported}
        self.floor = 0
        self.saved = False
        self.bodies: list[dict] = []          # every POST /config body, as sent
        self.save_fails = False               # the disk refuses idle.json: 500 idle_not_saved
        self.tts_loaded = False
        self.speaking = False
        self.tts_unloads: list[str] = []      # "" = the waiting form, "1" = if_idle
        self.idle_null = False                # the worker could not build its block this time (`idle: null`)

    def _idle(self) -> dict:
        kinds = {}
        for k in ("whisper", "text", "tts"):
            row = {"supported": self.supported[k], "reason": None if self.supported[k] else "runtime_missing",
                   "minutes": self.minutes[k], "default": 30 if k == "tts" else 5, "loaded": False, "busy": False,
                   "models": [], "vram_mb": None, "last_used_at": None, "idle_for_s": None, "unloads_in_s": None}
            if k == "whisper":
                row["floor"] = self.floor
            kinds[k] = row
        return {"version": 1, "saved": self.saved, "kinds": kinds}

    def _cuda_health(self) -> dict:
        h = super()._cuda_health()
        if self.v1:
            h["idle"] = None if self.idle_null else self._idle()
            h["idle_unload_min"] = None if self.minutes["whisper"] == "never" else self.minutes["whisper"]
        h["tts"] = {"supported": True, "installed": True, "loaded": self.tts_loaded, "speaking": self.speaking,
                    "state": "ready" if self.tts_loaded else "stopped", "vram_mb": 3300}
        return h

    def _config(self, body) -> httpx.Response:
        self.bodies.append(body)
        if not self.v1:                       # before MI: only the legacy key, anything else is a 400
            if "idle_unload_min" not in body:
                return httpx.Response(400, json={"error": 'expected {"idle_unload_min": number}'})
            self.configs.append(body.get("idle_unload_min"))
            self.minutes["whisper"] = self.idle = body.get("idle_unload_min")
            return httpx.Response(200, json={"ok": True, "idle_unload_min": self.idle})
        changes, floor = {}, None
        for key, value in body.items():
            if key in KEYS:
                if not _idle_value(value):
                    return httpx.Response(400, json={"error": "invalid_idle", "field": key, "detail": "bad value"})
                changes[KEYS[key]] = value
            elif key == "idle_unload_min":
                if not _idle_value(value, legacy=True):
                    return httpx.Response(400, json={"error": "invalid_idle", "field": key, "detail": "bad value"})
                changes["whisper"] = value
                self.configs.append(value)
            elif key == "whisper_floor_min":
                floor = value
        if changes and self.save_fails:
            return httpx.Response(500, json={"error": "idle_not_saved", "detail": "read-only file system"})
        self.minutes.update(changes)
        self.saved = self.saved or bool(changes)
        if floor is not None:
            self.floor = floor
        return httpx.Response(200, json={"ok": True, "idle": self._idle(), "ignored": [],
                                         "idle_unload_min": self.minutes["whisper"]})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.mode not in ("offline", "401"):
            if request.url.path == "/config":
                return self._config(json.loads(request.content or b"{}"))
            if request.url.path == "/tts/unload":
                self.tts_unloads.append(request.url.params.get("if_idle", ""))
                if self.speaking:
                    return httpx.Response(409, json={"error": "speaking", "detail": "speaking"})
                was, self.tts_loaded = self.tts_loaded, False
                return httpx.Response(200, json={"ok": True, "loaded": False, "was_loaded": was})
        return super().__call__(request)


@pytest.fixture
def cuda():
    return IdleCuda()


@pytest.fixture
async def ih(make_harness, cuda):
    return await make_harness(worker_transport=httpx.MockTransport(cuda))


def builtin_id(h) -> str:
    return next(r["id"] for r in h.svc.workers.rows() if r["builtin"])


def floors(cuda) -> list:
    return [b["whisper_floor_min"] for b in cuda.bodies if "whisper_floor_min" in b]


# ------------------------------------------------------------------ the client
async def test_the_client_forwards_the_idle_and_tts_blocks():
    fake = IdleCuda()
    fake.speaking, fake.tts_loaded = True, True
    c = OpenAICompatWorker("http://192.168.1.50:9000/v1", "tok", None, transport=httpx.MockTransport(fake))
    h = await c.health()
    assert idle_block(h)["kinds"]["tts"]["minutes"] == 30
    assert h["tts"]["speaking"] is True
    assert idle_block((await c.probe()))["version"] == 1
    body = await c.set_idle(whisper="never", tts=60)
    assert fake.bodies[-1] == {"whisper_idle_unload_min": "never", "tts_idle_unload_min": 60}
    assert body["idle"]["kinds"]["whisper"]["minutes"] == "never"
    await c.set_floor(3)
    assert fake.bodies[-1] == {"whisper_floor_min": 3}
    with pytest.raises(WorkerStatusError) as e:
        await c.set_idle(text=True)
    assert e.value.status == 400 and e.value.body["field"] == "text_idle_unload_min"
    with pytest.raises(WorkerTtsError) as e:
        await c.tts_unload(if_idle=True)
    assert e.value.status == 409 and e.value.code == "speaking" and fake.tts_unloads == ["1"]
    fake.speaking = False
    assert (await c.tts_unload(if_idle=True))["was_loaded"] is True
    await c.tts_unload()
    assert fake.tts_unloads == ["1", "1", ""]               # the proxy's waiting form is unchanged
    with pytest.raises(ValueError):
        await c.set_idle(bogus=5)
    await c.aclose()


async def test_a_plain_server_never_carries_an_idle_block():
    """Without our worker's markers the block is dropped like every other model-management field."""
    fake = IdleCuda()
    fake.markers = False
    c = OpenAICompatWorker("http://192.168.1.50:9000/v1", None, "whisper-1", transport=httpx.MockTransport(fake))
    assert idle_block(await c.health()) is None
    await c.aclose()


def test_idle_block_needs_kinds():
    assert idle_block({"idle": None}) is None and idle_block({"idle": {"version": 1}}) is None
    assert idle_block(None) is None
    assert idle_block({"idle": {"kinds": {}}}) == {"kinds": {}}


# ------------------------------------------------------------------ GET, worker mode
async def test_get_worker_mode_forwards_the_workers_kinds(ih, cuda):
    w = await add_remote(ih)
    r = await ih.client.get(f"/api/workers/{w['id']}/idle")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "worker" and body["worker_id"] == w["id"] and body["worker_name"] == "RTX laptop"
    assert body["saved"] is False and body["options"] == IDLE_OPTIONS
    assert body["options"] == [1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, "never"]
    assert body["kinds"]["whisper"] == cuda._idle()["kinds"]["whisper"]
    assert body["kinds"]["tts"]["minutes"] == 30 and body["read_at"].endswith("Z")


async def test_get_errors(ih, cuda):
    assert (await ih.client.get("/api/workers/nope/idle")).status_code == 404
    w = await add_remote(ih)
    cuda.mode = "offline"
    r = await ih.client.get(f"/api/workers/{w['id']}/idle")
    assert r.status_code == 503 and r.json()["error"] == "worker_offline"


async def test_a_plain_openai_server_is_idle_unsupported(make_harness):
    h = await make_harness(worker_transport=httpx.MockTransport(FakeSTT()))
    w = await add_remote(h)
    for r in (await h.client.get(f"/api/workers/{w['id']}/idle"),
              await h.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 5})):
        assert r.status_code == 409 and r.json()["error"] == "idle_unsupported"


# ------------------------------------------------------------------ PUT, worker mode
async def test_put_partial_posts_only_the_kinds_sent(ih, cuda):
    w = await add_remote(ih)
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json={"tts": 120})
    assert r.status_code == 200, r.text
    assert cuda.bodies[-1] == {"tts_idle_unload_min": 120}
    body = r.json()
    assert body["mode"] == "worker" and body["saved"] is True
    assert body["kinds"]["tts"]["minutes"] == 120 and body["kinds"]["whisper"]["minutes"] == 5   # re-read
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": "never", "text": 1})
    assert r.status_code == 200
    assert cuda.bodies[-1] == {"whisper_idle_unload_min": "never", "text_idle_unload_min": 1}
    assert r.json()["kinds"]["whisper"]["minutes"] == "never"
    # no legacy key was ever sent to this worker by the PUT
    assert not any("idle_unload_min" in b for b in cuda.bodies)


@pytest.mark.parametrize("body", [{}, {"whisper": 0}, {"whisper": 1441}, {"whisper": -5}, {"whisper": True},
                                  {"whisper": 5.0}, {"whisper": "5"}, {"whisper": "Never"}, {"whisper": None},
                                  {"speech": 5}, {"whisper": 5, "floor": 3}])
async def test_put_bad_bodies_are_422(ih, cuda, body):
    w = await add_remote(ih)
    sent = len(cuda.bodies)
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json=body)
    assert r.status_code == 422, body
    assert r.json()["error"] == "invalid_idle" and r.json()["detail"], r.json()
    assert len(cuda.bodies) == sent


async def test_the_422_says_which_field_and_what_it_takes(ih, cuda):
    """QA: the contract's shape, not pydantic's raw text."""
    w = await add_remote(ih)
    url = f"/api/workers/{w['id']}/idle"
    r = await ih.client.put(url, json={"text": 5, "whisper": 5.0})
    assert r.status_code == 422
    assert r.json() == {"error": "invalid_idle", "field": "whisper",
                        "detail": 'use a whole number of minutes 1–1440, or "never"'}
    r = await ih.client.put(url, json={"speech": 5})
    assert r.json() == {"error": "invalid_idle", "field": "speech",
                        "detail": "unknown setting 'speech'; use whisper, text or tts"}
    r = await ih.client.put(url, json={})
    assert r.json() == {"error": "invalid_idle", "detail": "send at least one of whisper, text, tts"}
    for bad in ([5], "5", None):
        r = await ih.client.put(url, json=bad)
        assert r.status_code == 422 and "field" not in r.json() and "JSON object" in r.json()["detail"]
    r = await ih.client.put(url, content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["error"] == "invalid_idle"
    # a bad body is refused before the worker is looked up
    r = await ih.client.put("/api/workers/nope/idle", json={"whisper": 0})
    assert r.status_code == 422 and r.json()["field"] == "whisper"
    assert cuda.bodies == []


async def test_put_a_kind_the_worker_lacks_is_409(make_harness):
    cuda = IdleCuda(tts_supported=False)
    h = await make_harness(worker_transport=httpx.MockTransport(cuda))
    w = await add_remote(h)
    r = await h.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 10, "tts": 5})
    assert r.status_code == 409 and r.json()["error"] == "kind_unsupported" and r.json()["kind"] == "tts"
    assert cuda.bodies == []                                   # nothing half-applied


async def test_put_errors(ih, cuda):
    assert (await ih.client.put("/api/workers/nope/idle", json={"whisper": 5})).status_code == 404
    w = await add_remote(ih)
    cuda.save_fails = True
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 10})
    assert r.status_code == 502
    assert r.json()["error"] == "worker_refused" and r.json()["worker"]["error"] == "idle_not_saved"
    cuda.mode = "offline"
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 10})
    assert r.status_code == 503 and r.json()["error"] == "worker_offline"


# ------------------------------------------------------------------ legacy mode
async def test_get_legacy_from_the_native_worker(make_harness, fake_worker):
    h = await make_harness()
    fake_worker.idle = 7
    r = await h.client.get(f"/api/workers/{builtin_id(h)}/idle")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "legacy" and body["kinds"]["whisper"]["minutes"] == 7
    assert body["kinds"]["whisper"]["supported"] is True and body["kinds"]["whisper"]["floor"] == 0
    for kind in ("text", "tts"):
        assert body["kinds"][kind] == {"supported": False, "reason": "worker_update_needed"}


@pytest.mark.parametrize("stored,shown", [(5.0, 5), (15, 15), (0, 0), (0.5, 0.5)])
async def test_legacy_minutes_are_whole_numbers_where_they_can_be(make_harness, fake_worker, stored, shown):
    """5, not 5.0; a legacy 0 stays 0 ("unload after every request"); a fraction stays a fraction."""
    h = await make_harness()
    fake_worker.idle = stored
    body = (await h.client.get(f"/api/workers/{builtin_id(h)}/idle")).json()
    assert body["kinds"]["whisper"]["minutes"] == shown
    assert type(body["kinds"]["whisper"]["minutes"]) is type(shown)
    assert body["saved"] is True                       # the app's setting is always stored (seeded at boot)


async def test_put_legacy_writes_the_setting_and_pushes_the_legacy_key(make_harness, fake_worker):
    h = await make_harness()
    wid = builtin_id(h)
    r = await h.client.put(f"/api/workers/{wid}/idle", json={"whisper": 15})
    assert r.status_code == 200, r.text
    assert h.svc.db.get_setting("model_idle_unload_min") == 15
    assert fake_worker.config_calls[-1] == 15 and r.json()["kinds"]["whisper"]["minutes"] == 15
    assert (await h.client.get("/api/settings")).json()["model_idle_unload_min"] == 15


async def test_put_legacy_refusals(make_harness, fake_worker):
    h = await make_harness()
    wid = builtin_id(h)
    calls = len(fake_worker.config_calls)
    r = await h.client.put(f"/api/workers/{wid}/idle", json={"whisper": "never"})
    assert r.status_code == 409 and r.json()["error"] == "never_unsupported"
    for kind in ("text", "tts"):
        r = await h.client.put(f"/api/workers/{wid}/idle", json={kind: 5})
        assert r.status_code == 409
        assert (r.json()["error"], r.json()["kind"]) == ("kind_unsupported", kind)
    assert len(fake_worker.config_calls) == calls and h.svc.db.get_setting("model_idle_unload_min") == 5
    fake_worker.online = False
    r = await h.client.put(f"/api/workers/{wid}/idle", json={"whisper": 5})
    assert r.status_code == 503 and r.json()["error"] == "worker_offline"


async def test_an_older_cuda_worker_is_legacy(make_harness):
    cuda = IdleCuda(v1=False)
    h = await make_harness(worker_transport=httpx.MockTransport(cuda))
    w = await add_remote(h)
    body = (await h.client.get(f"/api/workers/{w['id']}/idle")).json()
    assert body["mode"] == "legacy" and body["kinds"]["whisper"]["minutes"] == 5
    r = await h.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 30})
    assert r.status_code == 200 and cuda.bodies[-1] == {"idle_unload_min": 30}
    assert h.svc.db.get_setting("model_idle_unload_min") == 30


# ------------------------------------------------------------------ the health loop (QA W1)
async def test_health_never_pushes_to_a_worker_with_the_idle_block(ih, cuda):
    w = await add_remote(ih)
    await ih.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await ih.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 30})
    for _ in range(3):
        await ih.svc.health.tick()                     # the 10 s loop, three times
    r = await ih.client.put("/api/settings", json={"model_idle_unload_min": 7})
    assert r.status_code == 200
    assert cuda.minutes["whisper"] == 30               # the owner's value survives
    assert not any("idle_unload_min" in b for b in cuda.bodies)


async def test_health_still_pushes_to_a_legacy_worker(make_harness):
    cuda = IdleCuda(v1=False)
    h = await make_harness(worker_transport=httpx.MockTransport(cuda))
    w = await add_remote(h)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    cuda.idle = 9
    await h.svc.health.refresh()
    await h.svc.health.sync_idle_setting()
    assert cuda.configs[-1] == 5


# ------------------------------------------------------------------ Live's keep-warm floor
async def test_live_sets_and_clears_the_floor_on_a_v1_worker(ih, cuda):
    w = await add_remote(ih)
    sessions = []
    for _ in range(2):
        r = await ih.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "",
                                                              "worker_id": w["id"]})
        assert r.status_code == 201, r.text
        sessions.append(r.json()["session_id"])
    assert floors(cuda) == [WARM_MIN] and cuda.floor == WARM_MIN        # the second session adds nothing
    body = (await ih.client.get(f"/api/workers/{w['id']}/idle")).json()
    assert body["kinds"]["whisper"]["floor"] == WARM_MIN
    await ih.client.delete(f"/api/live/sessions/{sessions[0]}")
    assert cuda.floor == WARM_MIN                                         # one still open
    await ih.client.delete(f"/api/live/sessions/{sessions[1]}")
    assert floors(cuda) == [WARM_MIN, 0] and cuda.floor == 0
    assert not any("idle_unload_min" in b for b in cuda.bodies)          # never the persisted legacy key
    assert cuda.minutes["whisper"] == 5


async def test_live_on_a_default_v1_worker_never_sends_the_legacy_key(ih, cuda):
    w = await add_remote(ih)
    await ih.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await ih.svc.health.refresh()
    await ih.client.put("/api/settings", json={"model_idle_unload_min": 0})
    r = await ih.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": ""})
    assert r.status_code == 201, r.text
    await ih.svc.health.tick()
    await ih.client.delete(f"/api/live/sessions/{r.json()['session_id']}")
    assert floors(cuda) == [WARM_MIN, 0]
    assert not any("idle_unload_min" in b for b in cuda.bodies)


async def test_live_on_a_legacy_worker_keeps_the_old_push(make_harness):
    worker = FakeWorker()
    h = await make_harness(worker=worker)
    await h.client.put("/api/settings", json={"model_idle_unload_min": 0})
    r = await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": ""})
    assert r.status_code == 201, r.text
    assert worker.idle == WARM_MIN
    await h.client.delete(f"/api/live/sessions/{r.json()['session_id']}")
    assert worker.idle == 0


# ------------------------------------------------------------------ review W1: /health fails around Live
def _fail_health(h, wid, monkeypatch):
    from whisper_app.worker_client import WorkerOffline
    client = h.svc.pool.client(h.svc.workers.row(wid))

    async def down(fresh=False):
        raise WorkerOffline("timed out")
    monkeypatch.setattr(client, "health", down)
    return client


async def test_live_still_sets_and_clears_the_floor_when_health_fails(ih, cuda, monkeypatch):
    w = await add_remote(ih)
    await ih.svc.pool.probe(ih.svc.workers.row(w["id"]), force=True)    # the app has read it once: mode worker
    _fail_health(ih, w["id"], monkeypatch)
    r = await ih.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "",
                                                          "worker_id": w["id"]})
    assert r.status_code == 201, r.text
    assert cuda.floor == WARM_MIN
    await ih.client.delete(f"/api/live/sessions/{r.json()['session_id']}")
    assert floors(cuda) == [WARM_MIN, 0] and cuda.floor == 0
    assert not any("idle_unload_min" in b for b in cuda.bodies)


async def test_with_nothing_known_the_floor_is_tried(ih, cuda, monkeypatch):
    w = await add_remote(ih)
    ih.svc.pool.forget_probe(w["id"])
    _fail_health(ih, w["id"], monkeypatch)
    await ih.svc.live._warm(w["id"])
    assert floors(cuda) == [0] and not any("idle_unload_min" in b for b in cuda.bodies)


async def test_an_older_worker_that_refuses_the_floor_gets_the_legacy_push(make_harness, monkeypatch):
    cuda = IdleCuda(v1=False)
    h = await make_harness(worker_transport=httpx.MockTransport(cuda))
    w = await add_remote(h)
    h.svc.pool.forget_probe(w["id"])
    _fail_health(h, w["id"], monkeypatch)
    await h.svc.live._warm(w["id"])
    assert cuda.bodies == [{"whisper_floor_min": 0}, {"idle_unload_min": 5}]   # refused (400), then the old key


async def test_a_native_worker_with_health_down_keeps_the_legacy_path(make_harness, fake_worker):
    """The builtin Mac worker: health fails and nothing is cached, so the floor is tried; the pre-MI worker
    refuses it and the legacy sync runs (no exception, no crash in Live)."""
    h = await make_harness()
    wid = builtin_id(h)
    h.svc.pool.forget_probe(wid)
    h.svc.health.last = {}
    fake_worker.health_down = True
    await h.svc.live._warm(wid)
    assert fake_worker.floor_calls == [0]


# ------------------------------------------------------------------ review W2: the tick re-asserts the floor
async def test_the_tick_re_asserts_a_lost_floor(ih, cuda):
    w = await add_remote(ih)
    await ih.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    await ih.svc.health.refresh()
    r = await ih.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": ""})
    assert r.status_code == 201, r.text
    assert cuda.floor == WARM_MIN
    cuda.floor = 0                                   # the worker restarted mid-Live: the floor is transient
    await ih.svc.health.tick()
    assert cuda.floor == WARM_MIN
    await ih.svc.health.tick()                       # in step: nothing more is sent
    assert floors(cuda) == [WARM_MIN, WARM_MIN]
    cuda.mode = "offline"                            # the close's request fails
    await ih.client.delete(f"/api/live/sessions/{r.json()['session_id']}")
    cuda.mode = "verbose"
    assert cuda.floor == WARM_MIN
    await ih.svc.health.tick()
    assert cuda.floor == 0
    assert not any("idle_unload_min" in b for b in cuda.bodies)


async def test_a_v1_worker_with_idle_null_never_gets_the_legacy_key(ih, cuda):
    w = await add_remote(ih)
    await ih.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    cuda.idle_null = True
    await ih.svc.health.refresh()
    assert ih.svc.health.last["idle"] is None
    r = await ih.client.put("/api/settings", json={"model_idle_unload_min": 7})
    assert r.status_code == 200
    for _ in range(2):
        await ih.svc.health.tick()
    assert cuda.bodies == []                          # neither the legacy key nor a floor it cannot compare


async def test_a_put_to_a_v1_worker_with_idle_null_is_refused_not_sent_the_legacy_key(ih, cuda):
    w = await add_remote(ih)
    cuda.idle_null = True
    assert (await ih.client.get(f"/api/workers/{w['id']}/idle")).json()["mode"] == "legacy"
    r = await ih.client.put(f"/api/workers/{w['id']}/idle", json={"whisper": 30})
    assert r.status_code == 502 and r.json()["error"] == "worker_error"
    assert cuda.bodies == [] and ih.svc.db.get_setting("model_idle_unload_min") == 5
