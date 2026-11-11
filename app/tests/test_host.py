"""Decision 29: /api/host and the host helper protocol, with fake helper files (no real helper, nothing on the host)."""
import json
import os
import re
import time

import pytest

from whisper_app.worker_client import WorkerOffline


class FakeHelper:
    """Writes what worker/host-helper.sh would write into the test's helper dir."""

    def __init__(self, settings):
        self.dir, self.req = settings.helper_dir, settings.helper_requests_dir
        for d in (self.dir, self.req, os.path.join(self.dir, "status"), os.path.join(self.dir, "logs")):
            os.makedirs(d, exist_ok=True)

    def alive(self, age=0.0):
        with open(os.path.join(self.dir, "alive"), "w") as f:
            f.write(str(int(time.time() - age)))

    def host(self, **over):
        data = {"platform": "darwin", "os": "macOS 27.0", "chip": "Apple M5 Max", "memory_bytes": 38654705664,
                "lmstudio": {"found": True, "path": "/Users/you/.lmstudio/models"},
                "models_root": "/Users/you/.lmstudio/models",
                "models_present": ["mlx-community/whisper-large-v3-turbo"],
                "existing_env": {"path": "/Users/you/whisper-env", "ok": True},
                "app_env": {"path": "/app/.worker-env", "exists": False, "ok": False},
                "env": "/Users/you/whisper-env", "mode": "full", "worker_running": True, "apple_silicon": True,
                "gpu": None, "detected_at": "2026-10-22T14:00:00Z", **over}
        with open(os.path.join(self.dir, "host.json"), "w") as f:
            json.dump(data, f)

    def worker_state(self, state):
        with open(os.path.join(self.dir, "worker.state"), "w") as f:
            f.write(state)

    def status(self, aid, action, status, steps=None, error=None):
        keys = {"setup": ["check_python", "create_env", "install", "start_worker"], "uninstall":
                ["stop_worker", "remove_env"], "start": ["start_worker"]}.get(action, [action])
        steps = steps or {k: "done" if status == "done" else "pending" for k in keys}
        with open(os.path.join(self.dir, "status", f"{aid}.json"), "w") as f:
            json.dump({"id": aid, "action": action, "status": status,
                       "steps": [{"key": k, "label": k, "status": s} for k, s in steps.items()],
                       "error": error, "started_at": "2026-10-22T14:00:00Z", "finished_at": None}, f)

    def requests(self):
        return sorted(n for n in os.listdir(self.req) if n.endswith(".json"))

    def request(self, aid):
        with open(os.path.join(self.req, f"{aid}.json")) as f:
            return json.load(f)

    def pick_up(self):
        """Like the helper's poll: every request becomes a running status file."""
        for n in self.requests():
            body = self.request(n[:-5])
            os.remove(os.path.join(self.req, n))
            if body["action"] != "cancel":
                self.status(body["id"], body["action"], "running")


@pytest.fixture
def helper(settings):
    return FakeHelper(settings)


async def test_offline_helper(h, helper):
    info = (await h.client.get("/api/host")).json()
    assert info["helper"] == {"online": False, "last_seen": None}
    assert info["platform"] == "unknown" and info["gpu"] is None and info["action"] is None
    assert info["mode"] == "full"
    assert info["worker"]["state"] == "ready" and info["worker"]["worker_id"]     # the fake This Mac answers
    assert [m["key"] for m in info["models"]] == ["turbo", "large-v3"]
    r = await h.client.post("/api/host/actions", json={"action": "detect"})
    assert r.status_code == 503 and "offline" in r.json()["error"]
    helper.alive(age=6)                                                           # stale heartbeat
    info = (await h.client.get("/api/host")).json()
    assert info["helper"]["online"] is False and info["helper"]["last_seen"].endswith("Z")


async def test_host_info_shape(h, helper):
    helper.alive()
    helper.host()
    info = (await h.client.get("/api/host")).json()
    assert set(info) == {"helper", "os", "chip", "memory_bytes", "platform", "lmstudio", "models", "existing_env",
                         "gpu", "mode", "worker", "action"}
    assert info["helper"]["online"] is True
    assert (info["os"], info["chip"], info["memory_bytes"], info["platform"]) == (
        "macOS 27.0", "Apple M5 Max", 38654705664, "darwin")
    assert info["lmstudio"] == {"found": True, "path": "/Users/you/.lmstudio/models"}
    assert info["existing_env"] == {"path": "/Users/you/whisper-env", "ok": True}
    assert info["worker"] == {"state": "ready", "detail": "ready · default",
                              "worker_id": h.svc.workers.default()["id"]}
    assert set(info["models"][0]) == {"key", "model_id", "name", "size_bytes", "installed", "loaded", "download",
                                      "live_delay_sec"}
    assert all(m["installed"] for m in info["models"])                            # from the worker's /health


async def test_models_from_the_helper_scan_when_the_worker_is_down(h, helper):
    helper.alive()
    helper.host()
    helper.worker_state("stopped")
    h.worker.online = False
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    info = (await h.client.get("/api/host")).json()
    assert {m["key"]: m["installed"] for m in info["models"]} == {"turbo": True, "large-v3": False}
    assert info["worker"]["state"] == "stopped" and info["worker"]["detail"] == "worker not running"
    helper.worker_state("running")
    info = (await h.client.get("/api/host")).json()
    assert info["worker"]["state"] == "error"                                      # runs but doesn't answer
    helper.host(existing_env=None)
    info = (await h.client.get("/api/host")).json()
    assert info["worker"]["state"] == "not_set_up" and info["existing_env"] is None
    helper.host(mode="app-only")
    info = (await h.client.get("/api/host")).json()
    assert info["mode"] == "app-only"
    assert info["worker"] == {"state": "not_set_up", "detail": "app-only mode", "worker_id": None}
    assert (await h.client.get("/api/health")).json()["setup_detail"]["status"] == "app-only"   # mode from .env


async def test_linux_nvidia(h, helper):
    helper.alive()
    helper.host(platform="linux", os="Ubuntu 24.04.1 LTS", chip="AMD Ryzen 9", lmstudio={"found": False, "path": None},
                gpu={"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "docker_gpu": True})
    info = (await h.client.get("/api/host")).json()
    assert info["platform"] == "linux"
    assert info["gpu"] == {"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "docker_gpu": True}
    assert info["lmstudio"] == {"found": False, "path": None}


@pytest.mark.parametrize("body", [{"action": "cancel"}, {"action": "rm -rf /"}, {"action": "setup", "x": 1},
                                  {"action": "start", "reuse_env": True}, {}, {"action": ["setup"]},
                                  {"action": "setup", "reuse_env": "yes please"}])
async def test_request_validation(h, helper, body):
    helper.alive()
    r = await h.client.post("/api/host/actions", json=body)
    assert r.status_code == 422, r.text
    assert helper.requests() == []


@pytest.mark.parametrize("origin,ok", [(None, True), ("http://127.0.0.1:9000", True), ("http://localhost:5173", True),
                                       ("http://evil.example", False), ("null", False),
                                       ("http://127.0.0.1:9000.evil.example", False), ("http://localhost:9000", False)])
async def test_csrf_origin(h, helper, origin, ok):
    helper.alive()
    headers = {"Origin": origin} if origin else {}
    r = await h.client.post("/api/host/actions", json={"action": "detect"}, headers=headers)
    assert r.status_code == (202 if ok else 403), r.text
    assert len(helper.requests()) == (1 if ok else 0)
    if not ok:
        r = await h.client.post("/api/host/actions/abcdefgh1234/cancel", headers=headers)
        assert r.status_code == 403


async def test_setup_flow_request_status_cancel(h, helper):
    helper.alive()
    r = await h.client.post("/api/host/actions", json={"action": "setup", "reuse_env": True})
    assert r.status_code == 202
    aid = r.json()["id"]
    assert re.fullmatch(r"[a-z0-9-]{8,40}", aid)
    assert helper.requests() == [f"{aid}.json"]
    assert helper.request(aid) == {"id": aid, "action": "setup", "reuse_env": True}
    a = (await h.client.get(f"/api/host/actions/{aid}")).json()                # not picked up yet: queued
    assert a["status"] == "queued" and [s["status"] for s in a["steps"]] == ["pending"] * 4
    assert [s["key"] for s in a["steps"]] == ["check_python", "create_env", "install", "start_worker"]
    assert a["steps"][0]["label"] == "Checking Python" and a["error"] is None and a["log_tail"] == ""
    assert (await h.client.post("/api/host/actions", json={"action": "start"})).status_code == 409
    info = (await h.client.get("/api/host")).json()
    assert info["action"] == {"id": aid, "action": "setup", "status": "queued"}
    assert info["worker"]["state"] == "setting_up"
    helper.pick_up()
    with open(os.path.join(helper.dir, "logs", f"{aid}.log"), "w") as f:
        f.write("".join(f"line {i}\n" for i in range(50)))
    a = (await h.client.get(f"/api/host/actions/{aid}")).json()
    assert a["status"] == "running" and a["log_tail"].splitlines() == [f"line {i}" for i in range(30, 50)]
    r = await h.client.post(f"/api/host/actions/{aid}/cancel")
    assert r.status_code == 202 and r.json()["id"] == aid
    (req,) = helper.requests()
    body = helper.request(req[:-5])
    assert body["action"] == "cancel" and body["target"] == aid and re.fullmatch(r"[a-z0-9-]{8,40}", body["id"])
    helper.pick_up()
    helper.status(aid, "setup", "cancelled", {"check_python": "done", "create_env": "failed", "install": "pending",
                                              "start_worker": "pending"})
    assert (await h.client.post(f"/api/host/actions/{aid}/cancel")).status_code == 409
    assert (await h.client.get("/api/host/actions/nosuchaction1")).status_code == 404
    assert (await h.client.get("/api/host/actions/..%2F..%2Fhost")).status_code == 404
    assert (await h.client.post("/api/host/actions/nosuchaction1/cancel")).status_code == 404
    assert (await h.client.post("/api/host/actions", json={"action": "start"})).status_code == 202


async def test_unknown_action_says_the_helper_is_out_of_date(h, helper):
    helper.alive()
    helper.host()
    aid = "01bbbbbbbbbbbbbbbbbbbbbbbb"
    helper.status(aid, "setup", "failed", error="rejected: unknown action")
    a = (await h.client.get(f"/api/host/actions/{aid}")).json()
    assert a["error"] == "Helper out of date — restart it (`make helper-start`)"
    helper.host(platform="linux")
    a = (await h.client.get(f"/api/host/actions/{aid}")).json()
    assert "systemctl --user restart whisper-asr-helper.service" in a["error"]
    helper.status(aid, "setup", "failed", error="Checking Python failed")          # other errors pass through
    assert (await h.client.get(f"/api/host/actions/{aid}")).json()["error"] == "Checking Python failed"


async def test_failed_setup_is_error_state(h, helper):
    helper.alive()
    helper.host()
    helper.status("01aaaaaaaaaaaaaaaaaaaaaaaa", "setup", "failed", {"check_python": "failed"},
                  error="Checking Python failed: Python 3.10+ is needed")
    h.worker.online = False
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    info = (await h.client.get("/api/host")).json()
    assert info["worker"]["state"] == "error"
    assert info["worker"]["detail"] == "Checking Python failed: Python 3.10+ is needed"
    a = (await h.client.get("/api/host/actions/01aaaaaaaaaaaaaaaaaaaaaaaa")).json()
    assert a["error"].startswith("Checking Python failed") and a["steps"][0]["status"] == "failed"


async def test_worker_card_shows_the_restart_hint(h, helper):
    helper.alive()
    helper.host()
    helper.status("01cccccccccccccccccccccccc", "setup", "failed", error="rejected: unknown action")
    h.worker.online = False
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    info = (await h.client.get("/api/host")).json()
    assert info["worker"]["state"] == "error" and info["worker"]["detail"].startswith("Helper out of date")


async def test_start_gpu_is_passed_to_the_helper(h, helper):
    helper.alive()
    r = await h.client.post("/api/host/actions", json={"action": "start_gpu"})
    assert r.status_code == 202
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": "start_gpu"}


class Offline:
    async def health(self):
        raise WorkerOffline("down")

    async def probe(self):
        raise WorkerOffline("down")

    async def aclose(self):
        pass


async def test_setup_done_registers_this_mac_as_default(h, helper):
    """This Mac was disabled; the default (a laptop worker) is offline -> after setup This Mac is the default."""
    st = h.svc.workers
    mac = st.default()
    laptop = st.create(name="QA-laptop", kind="native", url="http://192.168.1.50:9", token="t" * 20)
    st.set_default(laptop["id"])
    st.update(mac["id"], {"enabled": False})
    h.svc.pool._clients[laptop["id"]] = ((laptop["kind"], laptop["url"], laptop["token"], laptop["model"], None), Offline())
    helper.alive()
    helper.host()
    assert (await h.client.get("/api/host")).json()["worker"]["state"] == "not_set_up"
    helper.status("01bbbbbbbbbbbbbbbbbbbbbbbb", "setup", "done")
    assert await h.svc.host.apply_outcomes() is True
    mac2 = st.row(mac["id"])
    assert mac2["enabled"] and mac2["is_default"]
    assert await h.svc.host.apply_outcomes() is False                              # applied once
    h.svc.pool.forget_probe(mac["id"])
    info = (await h.client.get("/api/host")).json()
    assert info["worker"]["state"] == "ready" and info["worker"]["worker_id"] == mac["id"]


async def test_setup_done_keeps_a_ready_default(h, helper, fake_worker):
    st = h.svc.workers
    mac = st.default()
    other = st.create(name="QA-other", kind="native", url="http://192.168.1.50:9", token="t" * 20)
    st.set_default(other["id"])
    h.svc.pool._clients[other["id"]] = ((other["kind"], other["url"], other["token"], other["model"], None), fake_worker)
    helper.alive()
    helper.status("01cccccccccccccccccccccccc", "setup", "done")
    await h.svc.host.apply_outcomes()
    assert st.default()["id"] == other["id"] and st.row(mac["id"])["enabled"]


async def test_uninstall_done_unregisters_this_mac(h, helper, fake_worker):
    st = h.svc.workers
    mac = st.default()
    helper.alive()
    helper.status("01dddddddddddddddddddddddd", "uninstall", "done")
    await h.svc.host.apply_outcomes()                                             # no other worker: stays default
    assert st.row(mac["id"])["is_default"] and st.row(mac["id"])["enabled"]
    other = st.create(name="QA-other", kind="native", url="http://192.168.1.50:9", token="t" * 20)
    h.svc.pool._clients[other["id"]] = ((other["kind"], other["url"], other["token"], other["model"], None), fake_worker)
    helper.status("01eeeeeeeeeeeeeeeeeeeeeeee", "uninstall", "done")
    await h.svc.host.apply_outcomes()
    assert st.default()["id"] == other["id"] and not st.row(mac["id"])["enabled"]
    info = (await h.client.get("/api/host")).json()
    assert info["worker"] == {"state": "not_set_up", "detail": "not registered on this machine", "worker_id": None}


async def test_sse_host_event_on_action_change(h, helper):
    helper.alive()
    await h.svc.host.tick()
    helper.status("01ffffffffffffffffffffffff", "start", "running")
    published = []
    orig = h.svc.broker.publish
    h.svc.broker.publish = lambda ev, data: published.append((ev, data)) or orig(ev, data)
    await h.svc.host.tick()
    assert published and published[-1][0] == "host"
    assert published[-1][1]["action"] == {"id": "01ffffffffffffffffffffffff", "action": "start", "status": "running"}
    published.clear()
    await h.svc.host.tick()
    assert published == []                                                         # nothing changed


# ------------------------------------------------------------------ P7: start_gpu registers the CUDA worker
def _fake_gpu(request):
    """The vendored CUDA worker's OpenAI-compatible API (no network)."""
    import httpx
    path = request.url.path
    if path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
    if path.endswith("/health"):
        return httpx.Response(200, json={"status": "ok", "device": "NVIDIA GeForce RTX 4070 Laptop GPU"})
    return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture
async def hg(make_harness):
    """A harness whose openai_compatible clients answer from _fake_gpu instead of the network."""
    import httpx
    return await make_harness(worker_transport=httpx.MockTransport(_fake_gpu))


async def test_start_gpu_done_registers_the_gpu_worker_as_default(hg, helper):
    from whisper_app.host import GPU_NAME, GPU_URL

    st = hg.svc.workers
    assert st.default()["builtin"] and st.default()["enabled"]                 # the Mac-era starting point
    helper.alive()
    helper.status("01gggggggggggggggggggggggg", "start_gpu", "done")
    assert await hg.svc.host.apply_outcomes() is True
    (gpu,) = [r for r in st.rows() if not r["builtin"]]
    assert (gpu["name"], gpu["kind"], gpu["url"]) == (GPU_NAME, "openai_compatible", GPU_URL)
    assert gpu["model"] == "large-v3-turbo" and gpu["enabled"] and gpu["is_default"]
    assert st.default()["id"] == gpu["id"]
    assert await hg.svc.host.apply_outcomes() is False                        # applied once
    assert len([r for r in st.rows() if r["url"] == GPU_URL]) == 1            # no duplicate on a second tick
    listing = (await hg.client.get("/api/workers")).json()["workers"]
    assert [w["name"] for w in listing if w["is_default"]] == [GPU_NAME]


async def test_start_gpu_done_gives_the_new_row_the_env_token(hg, helper):
    """#50 S0 deploy order, handled in code: the row is born carrying WORKER_TOKEN, so the worker can start
    requiring it without the console answering `auth failed` until the next boot."""
    from whisper_app.host import GPU_URL

    hg.svc.host.worker_token = "e" * 32
    helper.alive()
    helper.status("01mmmmmmmmmmmmmmmmmmmmmmmm", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    (gpu,) = [r for r in hg.svc.workers.rows() if r["url"] == GPU_URL]
    assert gpu["token"] == "e" * 32


async def test_start_gpu_done_enables_a_disabled_gpu_worker(hg, helper):
    from whisper_app.host import GPU_URL

    st = hg.svc.workers
    old = st.create(name="GPU worker (old save)", kind="openai_compatible", url=GPU_URL, enabled=False)
    helper.alive()
    helper.status("01hhhhhhhhhhhhhhhhhhhhhhhh", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    gpu = st.row(old["id"])
    assert gpu["enabled"] and gpu["is_default"] and gpu["name"] == "GPU worker (old save)"
    assert len([r for r in st.rows() if r["url"] == GPU_URL]) == 1            # the row is reused, not duplicated
    assert st.default()["id"] == old["id"]
    assert gpu["name"] == "GPU worker (old save)"                            # the name is not rewritten
    assert len(st.rows()) == 2                                               # builtin + this one


async def test_start_gpu_done_keeps_a_ready_default(hg, helper, monkeypatch):
    from whisper_app.host import GPU_URL

    st = hg.svc.workers
    mac = st.default()
    laptop = st.create(name="QA-laptop", kind="openai_compatible", url="http://192.168.1.50:9000/v1", token="t" * 20)
    st.set_default(laptop["id"])
    calls = []

    async def probe(row, force=False):
        calls.append((row["id"], force))
        return {"status": "ready"}

    monkeypatch.setattr(hg.svc.pool, "probe", probe)
    helper.alive()
    helper.status("01iiiiiiiiiiiiiiiiiiiiiiii", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    (gpu,) = [r for r in st.rows() if r["url"] == GPU_URL]
    assert gpu["enabled"] and not gpu["is_default"]
    assert st.default()["id"] == laptop["id"] and not st.row(mac["id"])["is_default"]
    assert calls == [(laptop["id"], True)]                                   # asked whether the current default is ready


async def test_start_gpu_done_takes_over_from_a_default_that_is_not_ready(hg, helper, monkeypatch):
    from whisper_app.host import GPU_URL

    st = hg.svc.workers
    laptop = st.create(name="QA-laptop", kind="openai_compatible", url="http://192.168.1.50:9000/v1", token="t" * 20)
    st.set_default(laptop["id"])

    async def probe(row, force=False):
        return {"status": "offline"}

    monkeypatch.setattr(hg.svc.pool, "probe", probe)
    helper.alive()
    helper.status("01jjjjjjjjjjjjjjjjjjjjjjjj", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    (gpu,) = [r for r in st.rows() if r["url"] == GPU_URL]
    assert gpu["is_default"] and st.default()["id"] == gpu["id"]
    assert st.row(laptop["id"])["enabled"]                                   # the old default stays enabled
    assert not st.row(laptop["id"])["is_default"]


async def test_start_gpu_failed_registers_nothing(hg, helper):
    from whisper_app.host import GPU_URL

    st = hg.svc.workers
    helper.alive()
    helper.status("01kkkkkkkkkkkkkkkkkkkkkkkk", "start_gpu", "failed", {"start_gpu": "failed"},
                  error="Starting GPU worker failed: docker is not installed")
    assert await hg.svc.host.apply_outcomes() is False
    assert [r for r in st.rows() if r["url"] == GPU_URL] == []
    assert st.default()["builtin"]


async def test_start_gpu_is_not_applied_twice(hg, helper):
    from whisper_app.host import GPU_URL

    helper.alive()
    helper.status("01llllllllllllllllllllllll", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    gpu = [r for r in hg.svc.workers.rows() if r["url"] == GPU_URL][0]
    hg.svc.workers.db.execute("UPDATE workers SET enabled=0 WHERE id=?", (gpu["id"],))
    assert await hg.svc.host.apply_outcomes() is False                       # a done action is only applied once
    assert hg.svc.workers.row(gpu["id"])["enabled"] == 0


# ------------------------------------------------------------------ P7: the app reads the platform from host.json
async def test_services_disables_the_builtin_on_linux_from_host_json(make_harness, settings, helper):
    from whisper_app.db import Database
    from whisper_app.workers import WorkerStore

    db = Database(settings.db_path)
    WorkerStore(db).seed_builtin("http://127.0.0.1:9001", "x" * 20)          # a Mac DB, builtin enabled + default
    db.close()
    helper.host(platform="linux", os="Ubuntu 24.04.1 LTS", chip="AMD Ryzen 9", lmstudio={"found": False, "path": None},
                gpu={"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "docker_gpu": True},
                existing_env=None, worker_running=False, apple_silicon=False, mode="app-only")
    h2 = await make_harness()
    b = h2.svc.workers.db.one("SELECT * FROM workers WHERE builtin=1")
    assert b is not None and not b["enabled"] and not b["is_default"]
    assert h2.svc.workers.db.one("SELECT COUNT(*) AS n FROM workers WHERE is_default=1")["n"] == 0
    (mac,) = (await h2.client.get("/api/workers")).json()["workers"]
    assert mac["builtin"] and mac["enabled"] is False and mac["is_default"] is False


async def test_services_keeps_the_builtin_on_darwin(make_harness, helper):
    helper.host()                                                             # platform: darwin
    h2 = await make_harness()
    (mac,) = h2.svc.workers.rows()
    assert mac["builtin"] and mac["enabled"] and mac["is_default"]


LINUX_HOST = {"platform": "linux", "os": "Ubuntu 24.04.1 LTS", "chip": "AMD Ryzen 9",
              "lmstudio": {"found": False, "path": None},
              "gpu": {"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "docker_gpu": True},
              "existing_env": None, "worker_running": False, "apple_silicon": False, "mode": "app-only"}


async def test_a_late_linux_host_json_disables_the_builtin(make_harness, helper):
    """Recovery: at boot there is no host.json yet, so the builtin is seeded as on macOS. When the helper's first
    detect lands with platform=linux, the next tick disables it and leaves no default."""
    h2 = await make_harness()
    b = h2.svc.workers.db.one("SELECT * FROM workers WHERE builtin=1")
    assert b is not None and b["enabled"] and b["is_default"]              # seeded before the platform was known

    helper.host(**LINUX_HOST)
    assert await h2.svc.host.apply_outcomes() is True
    b = h2.svc.workers.db.one("SELECT * FROM workers WHERE builtin=1")
    assert not b["enabled"] and not b["is_default"]
    assert h2.svc.workers.db.one("SELECT COUNT(*) AS n FROM workers WHERE is_default=1")["n"] == 0
    assert await h2.svc.host.apply_outcomes() is False                    # corrected once, then quiet


async def test_a_late_linux_host_json_moves_the_default_to_a_real_worker(make_harness, helper):
    h2 = await make_harness()
    gpu = h2.svc.workers.create(name="GPU worker (this machine)", kind="openai_compatible",
                                url="http://host.docker.internal:9000/v1", model="large-v3-turbo")
    assert h2.svc.workers.default()["builtin"]                            # the Mac-era default

    helper.host(**LINUX_HOST)
    await h2.svc.host.tick()
    b = h2.svc.workers.db.one("SELECT * FROM workers WHERE builtin=1")
    assert not b["enabled"] and not b["is_default"]
    assert h2.svc.workers.default()["id"] == gpu["id"]
    await h2.svc.host.tick()                                                # idempotent
    assert h2.svc.workers.default()["id"] == gpu["id"]


async def test_fresh_linux_db_starts_with_no_worker(make_harness, settings):
    """A brand-new install on Linux (empty DB + host.json platform=linux): the app must start.

    seed_builtin(platform="linux") returns without creating the builtin (correct: it is a Mac-only worker),
    so the DB has no row at all. Services.start() -> health.refresh() -> pool.default_client() must not
    dereference None (WorkerPool.client(None) returns the offline stub), so the lifespan survives and
    GET /api/health answers 200 with status worker_offline.
    """
    helper = FakeHelper(settings)
    helper.host(platform="linux", os="Ubuntu 24.04.1 LTS", chip="AMD Ryzen 9", lmstudio={"found": False, "path": None},
                gpu={"vendor": "nvidia", "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "docker_gpu": True},
                existing_env=None, worker_running=False, apple_silicon=False, mode="app-only")
    h2 = await make_harness()
    assert h2.svc.workers.rows() == []
    r = await h2.client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "worker_offline"
    workers = (await h2.client.get("/api/workers")).json()
    assert workers["workers"] == []
    assert workers["routing"]["fallback"] == "next_ready"
    # the default worker is simply offline: no probe crashes, and no job can be picked up
    assert not await h2.svc.health.refresh()
    assert await h2.svc.pool.ready_count() == 0
    assert await h2.svc.pool.pick(None, set()) is None


# ------------------------------------------------------------------ A76: Restart / Stop + Linux state + network
def _gpu_state(helper, word):
    with open(os.path.join(helper.dir, "gpu.state"), "w") as f:
        f.write(word)


def _tls_state(helper, word):
    with open(os.path.join(helper.dir, "tls.state"), "w") as f:
        f.write(word)


async def _linux_with_gpu_row(hg, helper, state="running"):
    helper.alive()
    helper.host(platform="linux", os="Ubuntu 24.04.1 LTS", chip="AMD Ryzen 9", lmstudio={"found": False, "path": None})
    helper.status("01gggggggggggggggggggggggg", "start_gpu", "done")
    await hg.svc.host.apply_outcomes()
    _gpu_state(helper, state)
    row = hg.svc.host._gpu_row()
    hg.svc.pool.forget_probe(row["id"])
    return row


async def test_linux_state_comes_from_the_cuda_row_not_the_builtin(hg, helper):
    row = await _linux_with_gpu_row(hg, helper)
    info = (await hg.client.get("/api/host")).json()
    assert info["worker"] == {"state": "ready", "detail": "ready · default", "worker_id": row["id"]}


async def test_linux_state_matrix(hg, helper):
    row = await _linux_with_gpu_row(hg, helper)
    orig = hg.svc.pool.probe

    async def down(r, force=False):
        return {"status": "offline", "error": "connection refused"} if r["id"] == row["id"] else await orig(r, force=force)

    hg.svc.pool.probe = down
    w = (await hg.client.get("/api/host")).json()["worker"]              # the container runs, the row does not answer
    assert (w["state"], w["detail"]) == ("error", "connection refused") and w["worker_id"] == row["id"]
    _gpu_state(helper, "exited")
    w = (await hg.client.get("/api/host")).json()["worker"]
    assert (w["state"], w["detail"]) == ("stopped", "worker not running") and w["worker_id"] == row["id"]
    _gpu_state(helper, "absent")
    w = (await hg.client.get("/api/host")).json()["worker"]
    assert w == {"state": "not_set_up", "detail": "no GPU worker on this machine", "worker_id": None}
    helper.status("01zzzzzzzzzzzzzzzzzzzzzzzz", "restart_gpu", "running")
    w = (await hg.client.get("/api/host")).json()["worker"]
    assert (w["state"], w["detail"]) == ("setting_up", "restarting the GPU worker")
    helper.status("01zzzzzzzzzzzzzzzzzzzzzzzz", "restart_gpu", "failed", error="Starting GPU worker failed: boom")
    w = (await hg.client.get("/api/host")).json()["worker"]
    assert (w["state"], w["detail"]) == ("error", "Starting GPU worker failed: boom")


async def test_linux_with_no_row_and_no_container_is_not_set_up(h, helper):
    helper.alive()
    helper.host(platform="linux", lmstudio={"found": False, "path": None})
    _gpu_state(helper, "absent")
    w = (await h.client.get("/api/host")).json()["worker"]
    assert w == {"state": "not_set_up", "detail": "no GPU worker on this machine", "worker_id": None}


@pytest.mark.parametrize("action", ["stop_gpu", "restart_gpu"])
async def test_stop_and_restart_gpu_go_to_the_helper_on_linux(hg, helper, action):
    await _linux_with_gpu_row(hg, helper)
    r = await hg.client.post("/api/host/actions", json={"action": action})
    assert r.status_code == 202, r.text
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": action}


async def test_stop_gpu_restart_and_force_are_refused_where_they_do_not_apply(h, helper):
    helper.alive()
    helper.host()                                                                  # a Mac
    for action in ("stop_gpu", "restart_gpu"):
        r = await h.client.post("/api/host/actions", json={"action": action})
        assert r.status_code == 422 and r.json()["error"] == "not available on this machine"
    helper.host(platform="linux")
    r = await h.client.post("/api/host/actions", json={"action": "restart"})
    assert r.status_code == 422 and r.json()["error"] == "not available on this machine"
    r = await h.client.post("/api/host/actions", json={"action": "start_gpu", "force": True})
    assert r.status_code == 422 and "force" in r.json()["error"]
    assert helper.requests() == []


async def test_mac_restart_goes_to_the_helper(h, helper):
    helper.alive()
    helper.host()
    r = await h.client.post("/api/host/actions", json={"action": "restart"})
    assert r.status_code == 202
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": "restart"}


async def test_stop_is_refused_while_a_job_runs_on_that_worker_unless_forced(h, helper):
    helper.alive()
    helper.host()
    wid = h.svc.workers.default()["id"]
    h.svc.runner.active[wid] = "01jobjobjobjobjobjobjobjob"
    for action in ("stop", "restart"):
        r = await h.client.post("/api/host/actions", json={"action": action})
        assert r.status_code == 409 and r.json()["code"] == "jobs_running", r.text
    assert helper.requests() == []
    r = await h.client.post("/api/host/actions", json={"action": "restart", "force": True})
    assert r.status_code == 202
    h.svc.runner.active.clear()


async def test_stop_is_not_blocked_by_a_job_on_another_worker(h, helper):
    helper.alive()
    helper.host()
    h.svc.runner.active["some-other-worker"] = "01jobjobjobjobjobjobjobjob"
    r = await h.client.post("/api/host/actions", json={"action": "stop"})
    assert r.status_code == 202
    h.svc.runner.active.clear()


async def test_restart_gpu_done_registers_like_start_gpu(hg, helper):
    from whisper_app.host import GPU_URL

    helper.alive()
    helper.status("01rrrrrrrrrrrrrrrrrrrrrrrr", "restart_gpu", "done")
    assert await hg.svc.host.apply_outcomes() is True
    assert len([r for r in hg.svc.workers.rows() if r["url"] == GPU_URL]) == 1


@pytest.mark.parametrize("bind,tls,want", [(None, False, "local"), ("127.0.0.1", False, "local"),
                                           ("::1", False, "local"), ("0.0.0.0", False, "network"),
                                           ("::", False, "network"), ("192.168.1.50", False, "network"),
                                           (None, True, "network"), ("127.0.0.1", True, "network")])
async def test_app_published_in_settings(h, helper, monkeypatch, bind, tls, want):
    if bind is None:
        monkeypatch.delenv("APP_BIND", raising=False)
    else:
        monkeypatch.setenv("APP_BIND", bind)
    if tls:
        _tls_state(helper, "on")
    body = (await h.client.get("/api/settings")).json()
    assert body["app_published"] == want


# ------------------------------------------------------------------ A76 review: the stop/restart race, sessions, registering
async def test_the_queue_is_held_while_a_stop_or_restart_runs(h, helper):
    helper.alive()
    helper.host()
    assert h.svc.host.queue_held() is False
    helper.status("01hhhhhhhhhhhhhhhhhhhhhhhh", "restart", "running")
    assert h.svc.host.queue_held() is True and h.svc.runner.hold_fn() is True
    helper.status("01hhhhhhhhhhhhhhhhhhhhhhhh", "restart", "done")
    assert h.svc.host.queue_held() is False
    helper.status("01iiiiiiiiiiiiiiiiiiiiiiii", "start", "running")             # a start is not a stop: no hold
    assert h.svc.host.queue_held() is False


async def test_the_hold_is_released_after_the_cap(h, helper, monkeypatch):
    from whisper_app import host as hostmod
    helper.alive()
    helper.host()
    helper.status("01jjjjjjjjjjjjjjjjjjjjjjjj", "stop", "running")
    assert h.svc.host.queue_held() is True
    monkeypatch.setattr(hostmod, "NETWORK_HOLD_MAX_SEC", -1)
    assert h.svc.host.queue_held() is False                                      # a stuck status can't starve the queue


async def test_live_and_preview_sessions_block_a_stop_unless_forced(h, helper):
    helper.alive()
    helper.host()
    wid = h.svc.workers.default()["id"]
    h.svc.host.sessions_on = lambda w: 1 if w == wid else 0
    r = await h.client.post("/api/host/actions", json={"action": "stop"})
    assert r.status_code == 409 and r.json()["code"] == "jobs_running"
    assert (await h.client.post("/api/host/actions", json={"action": "stop", "force": True})).status_code == 202


def test_services_wires_live_and_preview_into_the_guard(h):
    assert h.svc.host.sessions_on is not None
    assert h.svc.host.sessions_on("nobody") == 0


async def test_a_running_container_without_a_registered_row_reads_as_registering_not_error(h, helper):
    helper.alive()
    helper.host(platform="linux", lmstudio={"found": False, "path": None})
    _gpu_state(helper, "running")
    w = (await h.client.get("/api/host")).json()["worker"]
    assert w["state"] == "setting_up" and "registering" in w["detail"] and w["worker_id"] is None
