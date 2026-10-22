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
    h.svc.pool._clients[laptop["id"]] = ((laptop["kind"], laptop["url"], laptop["token"], laptop["model"]), Offline())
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
    h.svc.pool._clients[other["id"]] = ((other["kind"], other["url"], other["token"], other["model"]), fake_worker)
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
    h.svc.pool._clients[other["id"]] = ((other["kind"], other["url"], other["token"], other["model"]), fake_worker)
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
