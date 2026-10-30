"""P10 MW3: the Wyoming network switch — /api/wyoming/network, the `wyoming_network` helper action on the app side
(host.py) and the pure rules (wyoming_network.py). Fake helper files only: no real helper, .env or container."""
import asyncio
import json
import os
import re
import time

import pytest

from whisper_app import wyoming_network as wn
from whisper_app.host import LABELS, MAC_LABELS, STEPS, steps_for
from whisper_app.wyoming_listeners import NetConfig

HERE = os.path.dirname(__file__)
EVIL = {"Origin": "http://evil.example"}
LAN = "192.168.1.50"
IFACES = [
    {"address": LAN, "iface": "wlp3s0", "kind": "wifi", "default": True},
    {"address": "192.168.1.51", "iface": "enp4s0", "kind": "ethernet", "default": False},
    {"address": "172.17.0.1", "iface": "docker0", "kind": "docker", "default": False},
    {"address": "100.100.1.2", "iface": "tailscale0", "kind": "vpn", "default": False},
    {"address": "169.254.10.20", "iface": "enp5s0", "kind": "link_local", "default": False},
]


class Fake:
    """What worker/host-helper.sh + worker/wyoming-network.sh write into the helper dirs."""

    def __init__(self, settings):
        self.dir, self.req = settings.helper_dir, settings.helper_requests_dir
        for d in (self.dir, self.req, os.path.join(self.dir, "status"), os.path.join(self.dir, "logs")):
            os.makedirs(d, exist_ok=True)

    def alive(self):
        with open(os.path.join(self.dir, "alive"), "w") as f:
            f.write(str(int(time.time())))

    def host(self, platform="linux", interfaces=IFACES, env=None, **over):
        data = {"platform": platform, "os": "Linux", "mode": "app-only", "interfaces": interfaces,
                "wyoming_env": env, "addresses": [i["address"] for i in interfaces or [] if isinstance(i, dict)], **over}
        if interfaces is None:
            data.pop("interfaces")
        with open(os.path.join(self.dir, "host.json"), "w") as f:
            json.dump(data, f)

    def status(self, aid, action, status, steps, params=None, code=None, error=None, finished="2026-10-30T10:00:00Z"):
        with open(os.path.join(self.dir, "status", f"{aid}.json"), "w") as f:
            json.dump({"id": aid, "action": action, "status": status,
                       "steps": [{"key": k, "label": LABELS[k], "status": s} for k, s in steps.items()],
                       "error": error, "started_at": "2026-10-30T09:59:50Z",
                       "finished_at": finished if status != "running" else None, "params": params, "code": code}, f)

    def requests(self):
        return sorted(n[:-5] for n in os.listdir(self.req) if n.endswith(".json"))

    def request(self, aid):
        with open(os.path.join(self.req, f"{aid}.json")) as f:
            return f.read()


@pytest.fixture
def fake(settings):
    return Fake(settings)


@pytest.fixture
def net_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = "47300-47309"
    return settings


@pytest.fixture
async def nh(net_settings, make_harness):
    return await make_harness()


def ready(fake, **host):
    fake.alive()
    fake.host(**host)


def add_running_job(h, jid="JOBRUN0000000001"):
    h.svc.db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
                     " VALUES(?, 'a.wav', 'upload', 10, 'en', 'running', 'turbo', '2026-10-30T10:00:00Z')", (jid,))
    return jid


async def post(h, body, **kw):
    return await h.client.post("/api/wyoming/network", json=body, **kw)


# ---------------------------------------------------------------- GET
async def test_get_shape_without_a_helper(nh):
    r = await nh.client.get("/api/wyoming/network")
    assert r.status_code == 200
    v = r.json()
    assert set(v) == {"state", "bind", "bind_all", "ports", "published", "platform", "peer_visible", "helper", "addresses",
                      "default_ports", "reserved_ports", "warnings", "jobs_running", "action", "pending",
                      "last_applied", "fallback"}
    assert v["state"] == "unpublished" and v["bind"] == "127.0.0.1" and v["ports"] == {"from": 47300, "to": 47309}
    assert v["helper"] == {"online": False} and v["platform"] == "unknown" and v["peer_visible"] is False
    assert v["addresses"] == [] and v["action"] is None and v["pending"] is None and v["last_applied"] is None
    assert v["fallback"] is None
    assert v["warnings"] == ["peer_unknown", "addresses_unknown"] and v["jobs_running"] == 0
    assert v["default_ports"] == {"from": 10310, "to": 10319} and {9000, 10320, 1234} <= set(v["reserved_ports"])


async def test_addresses_view(nh, fake):
    ready(fake, interfaces=IFACES + [{"address": LAN, "iface": "dup", "kind": "wifi"},
                                     {"address": "127.0.0.1", "iface": "lo", "kind": "other"},
                                     {"address": "1.2.3.4;rm", "iface": "x", "kind": "wifi"},
                                     {"address": "10.0.0.5", "iface": "zz0", "kind": "weird"}, "junk"])
    v = (await nh.client.get("/api/wyoming/network")).json()
    rows = {a["address"]: a for a in v["addresses"]}
    assert list(rows) == [LAN, "192.168.1.51", "172.17.0.1", "100.100.1.2", "169.254.10.20", "10.0.0.5"]
    assert rows[LAN] == {"address": LAN, "iface": "wlp3s0", "kind": "wifi", "usable": True, "reason": None,
                         "recommended": True}
    assert rows["192.168.1.51"]["usable"] and not rows["192.168.1.51"]["recommended"]
    assert [(rows[a]["usable"], rows[a]["reason"]) for a in ("172.17.0.1", "100.100.1.2", "169.254.10.20")] == [
        (False, "docker"), (False, "vpn"), (False, "link_local")]
    assert rows["10.0.0.5"]["kind"] == "other" and rows["10.0.0.5"]["usable"]
    assert v["warnings"] == [] and v["platform"] == "linux" and v["peer_visible"] is True


def test_recommended_without_a_default_route_prefers_ethernet_then_wifi():
    rows = wn.addresses({"interfaces": [{"address": "10.0.0.5", "kind": "other"},
                                        {"address": LAN, "kind": "wifi"},
                                        {"address": "192.168.1.51", "kind": "ethernet"}]})
    assert [r["address"] for r in rows if r["recommended"]] == ["192.168.1.51"]
    assert [r for r in wn.addresses({"interfaces": [{"address": "172.17.0.1", "kind": "docker",
                                                     "default": True}]}) if r["recommended"]] == []


@pytest.mark.parametrize("published, bind, env, want", [
    ("", "127.0.0.1", None, "unpublished"),
    ("1", "127.0.0.1", {"override": True, "bind": "127.0.0.1", "ports": "47300-47309"}, "local"),
    ("1", LAN, {"override": True, "bind": LAN, "ports": "47300-47309"}, "lan"),
    ("1", LAN, {"override": True, "bind": "127.0.0.1", "ports": "47300-47309"}, "restart_needed"),
    ("1", LAN, {"override": True, "bind": LAN, "ports": "47310-47319"}, "restart_needed"),
    ("1", LAN, {"override": False, "bind": LAN, "ports": None}, "restart_needed"),
    ("", "127.0.0.1", {"override": True, "bind": None, "ports": None}, "restart_needed"),
    ("", "127.0.0.1", {"override": False, "bind": LAN, "ports": None}, "unpublished"),
])
async def test_states_from_running_and_desired(net_settings, make_harness, fake, published, bind, env, want):
    net_settings.wyoming_published, net_settings.wyoming_bind = published, bind
    h = await make_harness()
    ready(fake, env=env)
    assert (await h.client.get("/api/wyoming/network")).json()["state"] == want


def test_state_applying_and_pending_win():
    net = NetConfig(published=True)
    assert wn.state(net, {}, {"action": "wyoming_network", "status": "queued"}, {"mode": "lan"}) == "applying"
    assert wn.state(net, {}, {"action": "wyoming_network_check", "status": "running"}, None) == "local"
    assert wn.state(net, {}, {"action": "wyoming_network", "status": "failed"}, {"mode": "lan"}) == "pending"


# ---------------------------------------------------------------- POST: the request the helper gets
async def test_lan_apply_writes_exactly_the_five_fields(nh, fake):
    ready(fake)
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 202, r.text
    aid = r.json()["id"]
    assert fake.requests() == [aid]
    raw = fake.request(aid)
    assert json.loads(raw) == {"id": aid, "action": "wyoming_network", "mode": "lan", "bind": LAN,
                               "ports": "47300-47309"}
    assert "APP_BIND" not in raw and "APP_HOST_PORT" not in raw
    net = r.json()["network"]
    assert net["state"] == "applying" and net["action"]["status"] == "queued"
    assert [(s["key"], s["label"]) for s in net["action"]["steps"]] == [
        ("save", "Saving settings"), ("restart", "Restarting the app"), ("check", "Checking the ports")]
    assert net["action"]["params"] == {"mode": "lan", "bind": LAN, "ports": {"from": 47300, "to": 47309}}
    assert net["action"]["code"] is None


async def test_local_apply_and_a_chosen_range(nh, fake):
    ready(fake)
    r = await post(nh, {"mode": "local", "ports": {"from": 47320, "to": 47329}})
    assert r.status_code == 202, r.text
    assert json.loads(fake.request(r.json()["id"])) == {
        "id": r.json()["id"], "action": "wyoming_network", "mode": "local", "bind": "127.0.0.1",
        "ports": "47320-47329"}


async def test_no_app_bind_anywhere_in_the_network_code():
    import whisper_app.wyoming_network as mod
    src = open(mod.__file__, encoding="utf-8").read()
    assert "APP_BIND=" not in src
    script = os.path.join(HERE, "..", "..", "worker", "wyoming-network.sh")
    if os.path.exists(script):
        text = open(script, encoding="utf-8").read()
        assert not re.search(r"printf[^\n]*APP_BIND|echo[^\n]*APP_BIND=", text)


@pytest.mark.parametrize("body, code, field", [
    ({}, "invalid_mode", "mode"),
    ({"mode": "world"}, "invalid_mode", "mode"),
    ({"mode": "lan"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "::1"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "fe80::1"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "0.0.0.0"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "127.0.0.1"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "192.168.1.050"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "1.2.3.4;touch pwned"}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "224.0.0.1"}, "invalid_bind", "bind"),
    ({"mode": "local", "bind": LAN}, "invalid_bind", "bind"),
    ({"mode": "lan", "bind": "192.168.1.99"}, "bind_not_detected", "bind"),        # a placeholder, not on this host
    ({"mode": "lan", "bind": "172.17.0.1"}, "bind_not_usable", "bind"),
    ({"mode": "lan", "bind": "100.100.1.2"}, "bind_not_usable", "bind"),
    ({"mode": "lan", "bind": "169.254.10.20"}, "bind_not_usable", "bind"),
    ({"mode": "lan", "bind": LAN, "ports": "10310-10319"}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 10310}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": "10310", "to": 10319}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": True, "to": 10319}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 1000, "to": 1009}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 10319, "to": 10310}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 65530, "to": 65540}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 10310, "to": 10319, "x": 1}}, "invalid_ports", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 20000, "to": 20128}}, "port_span", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 10315, "to": 10324}}, "ports_reserved", "ports"),
    ({"mode": "lan", "bind": LAN, "ports": {"from": 8995, "to": 9004}}, "ports_reserved", "ports"),
])
async def test_every_422_has_its_code_and_field(nh, fake, body, code, field):
    ready(fake)
    r = await post(nh, body)
    assert r.status_code == 422, r.text
    j = r.json()
    assert (j["code"], j["field"]) == (code, field), j
    assert j["error"] == j["detail"]
    assert fake.requests() == []


async def test_ports_reserved_names_the_port_and_app_host_port_counts(net_settings, make_harness, fake):
    net_settings.app_host_port = 8010
    h = await make_harness()
    ready(fake)
    r = await post(h, {"mode": "lan", "bind": LAN, "ports": {"from": 8005, "to": 8014}})
    assert r.status_code == 422 and r.json()["code"] == "ports_reserved" and r.json()["reserved"] == [8010]
    assert "8010" in r.json()["error"]


async def test_unknown_fields_and_non_boolean_flags_are_plain_422(nh, fake):
    ready(fake)
    for body in ({"mode": "lan", "bind": LAN, "app_bind": "0.0.0.0"}, {"mode": "lan", "bind": LAN, "wait": "yes"}):
        r = await post(nh, body)
        assert r.status_code == 422 and "code" not in r.json()
    assert fake.requests() == []


async def test_helper_offline_is_503_and_unknown_platform_409(nh, fake):
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 503 and r.json()["code"] == "helper_offline"
    fake.alive()                                           # alive, but no host.json yet
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 409 and r.json()["code"] == "platform_unknown"
    assert fake.requests() == []


async def test_cross_origin_writes_are_refused(nh, fake):
    ready(fake)
    assert (await post(nh, {"mode": "lan", "bind": LAN}, headers=EVIL)).status_code == 403
    assert (await nh.client.delete("/api/wyoming/network/pending", headers=EVIL)).status_code == 403
    assert fake.requests() == []


async def test_same_as_running_is_200_and_never_calls_the_helper(net_settings, make_harness, fake):
    net_settings.wyoming_published, net_settings.wyoming_bind = "1", LAN
    h = await make_harness()
    fake.host(env={"override": True, "bind": LAN, "ports": "47300-47309"})   # no heartbeat: offline is fine here
    r = await post(h, {"mode": "lan", "bind": LAN})
    assert r.status_code == 200 and r.json()["changed"] is False and r.json()["network"]["state"] == "lan"
    assert fake.requests() == []
    # .env asks for something else (restart_needed): refused — a rollback would restore an .env never run
    ready(fake, env={"override": True, "bind": "127.0.0.1", "ports": "47300-47309"})
    for body in ({"mode": "lan", "bind": LAN}, {"mode": "local"}, {"mode": "local", "check_only": True}):
        r = await post(h, body)
        assert r.status_code == 409 and r.json()["code"] == "env_differs_from_running", r.text
    assert fake.requests() == []


async def test_listeners_outside_the_new_range_are_named(nh, fake):
    ready(fake)
    r = await nh.client.post("/api/wyoming/listeners", json={"name": "Assist EN", "port": 47301})
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    off = await nh.client.post("/api/wyoming/listeners", json={"name": "Spare", "port": 47302, "enabled": False})
    assert off.status_code == 201
    r = await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 47310, "to": 47319}})
    assert r.status_code == 409 and r.json()["code"] == "listeners_outside_range" and r.json()["ids"] == [lid]
    assert fake.requests() == []
    assert (await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 47300, "to": 47305}})).status_code == 202



async def test_a_range_from_10200_is_accepted_and_sent_to_the_helper(nh, fake):
    # 30 Oct (owner): 10200/10201 are no longer reserved, so HA's existing Wyoming entries can be reused
    ready(fake)
    r = await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 10200, "to": 10219}})
    assert r.status_code == 202, r.text
    assert json.loads(fake.request(r.json()["id"]))["ports"] == "10200-10219"


async def test_has_10200_10302_range_fits_the_128_port_cap(nh, fake):
    # HA's entries: 10200 EN TTS, 10201 AR TTS, 10300 EN STT, 10302 AR STT -> 103 ports (cap 100 -> 128, 30 Oct)
    ready(fake)
    r = await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 10200, "to": 10302}})
    assert r.status_code == 202, r.text
    assert json.loads(fake.request(r.json()["id"]))["ports"] == "10200-10302"


async def test_a_10200_range_holding_the_proxy_port_is_refused(net_settings, make_harness, fake):
    net_settings.lm_proxy_port = 10210
    h = await make_harness()
    ready(fake)
    r = await post(h, {"mode": "lan", "bind": LAN, "ports": {"from": 10200, "to": 10219}})
    assert r.status_code == 422 and r.json()["code"] == "ports_reserved" and r.json()["reserved"] == [10210]

async def test_darwin_lan_apply_is_allowed_with_mac_peer_hidden(nh, fake):
    ready(fake, platform="darwin", interfaces=[{"address": LAN, "iface": "en0", "kind": "wifi", "default": True}])
    v = (await nh.client.get("/api/wyoming/network")).json()
    assert v["warnings"] == ["mac_peer_hidden"] and v["peer_visible"] is False
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 202 and r.json()["network"]["warnings"] == ["mac_peer_hidden"]
    assert [s["label"] for s in r.json()["network"]["action"]["steps"]] == [
        "Saving settings", "Restarting the app", "Checking the ports"]


async def test_helper_busy_is_409(nh, fake):
    ready(fake)
    fake.status("01busy0000000000000000000a", "detect", "running", {"detect": "running"})
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 409 and r.json()["code"] == "helper_busy"


# ---------------------------------------------------------------- running jobs: refuse, or wait and apply
async def test_running_jobs_refuse_then_wait_and_apply_once(nh, fake):
    ready(fake)
    jid = add_running_job(nh)
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 409 and r.json()["code"] == "jobs_running" and r.json()["count"] == 1
    r = await post(nh, {"mode": "lan", "bind": LAN, "wait": True})
    assert r.status_code == 202 and r.json()["pending"] is True
    v = r.json()["network"]
    assert v["state"] == "pending" and v["jobs_running"] == 1
    assert v["pending"]["mode"] == "lan" and v["pending"]["bind"] == LAN and v["pending"]["ports"] == {
        "from": 47300, "to": 47309} and v["pending"]["since"]
    assert fake.requests() == []
    r = await post(nh, {"mode": "local", "wait": True})
    assert r.status_code == 409 and r.json()["code"] == "already_pending"
    await nh.svc.host.tick()
    assert fake.requests() == []                            # still running: nothing starts
    nh.svc.db.execute("UPDATE jobs SET status='done' WHERE id=?", (jid,))
    await nh.svc.host.tick()
    await nh.svc.host.tick()
    reqs = fake.requests()
    assert len(reqs) == 1                                  # exactly once
    assert json.loads(fake.request(reqs[0]))["bind"] == LAN
    v = (await nh.client.get("/api/wyoming/network")).json()
    assert v["pending"] is None and v["state"] == "applying"


async def test_queued_jobs_do_not_block(nh, fake):
    ready(fake)
    nh.svc.db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
                      " VALUES('JOBQ', 'a.wav', 'upload', 10, 'en', 'failed', 'turbo', '2026-10-30T10:00:00Z')")
    assert (await post(nh, {"mode": "lan", "bind": LAN})).status_code == 202


async def test_pending_waits_for_an_offline_or_busy_helper(nh, fake):
    ready(fake)
    nh.svc.host.set_network_pending("lan", LAN, 47300, 47309)
    os.remove(os.path.join(fake.dir, "alive"))
    await nh.svc.host.tick()
    assert fake.requests() == [] and nh.svc.host.network_pending() is not None
    fake.alive()
    fake.status("01busy0000000000000000000b", "detect", "running", {"detect": "running"})
    await nh.svc.host.tick()
    assert fake.requests() == [] and nh.svc.host.network_pending() is not None
    fake.status("01busy0000000000000000000b", "detect", "done", {"detect": "done"})
    await nh.svc.host.tick()
    assert len(fake.requests()) == 1 and nh.svc.host.network_pending() is None


async def test_delete_pending(nh, fake):
    ready(fake)
    add_running_job(nh)
    assert (await post(nh, {"mode": "lan", "bind": LAN, "wait": True})).status_code == 202
    assert (await nh.client.delete("/api/wyoming/network/pending")).status_code == 204
    assert (await nh.client.get("/api/wyoming/network")).json()["pending"] is None
    r = await nh.client.delete("/api/wyoming/network/pending")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


async def test_check_only_is_a_dry_run_even_while_jobs_run(nh, fake):
    ready(fake)
    add_running_job(nh)
    r = await post(nh, {"mode": "lan", "bind": LAN, "check_only": True})
    assert r.status_code == 202, r.text
    body = json.loads(fake.request(r.json()["id"]))
    assert body["action"] == "wyoming_network_check" and set(body) == {"id", "action", "mode", "bind", "ports"}
    a = r.json()["network"]["action"]
    assert [(s["key"], s["label"]) for s in a["steps"]] == [("preflight", "Checking the settings")]
    assert r.json()["network"]["state"] == "unpublished"          # a dry run is never "applying"


# ---------------------------------------------------------------- progress, cancel, /api/host/actions
async def test_progress_params_code_and_cancel(nh, fake):
    ready(fake)
    aid = (await post(nh, {"mode": "lan", "bind": LAN})).json()["id"]
    r = await nh.client.post(f"/api/host/actions/{aid}/cancel")           # still queued: cancellable
    assert r.status_code == 202
    os.remove(os.path.join(fake.req, f"{aid}.json"))
    for n in fake.requests():
        os.remove(os.path.join(fake.req, f"{n}.json"))
    params = {"mode": "lan", "bind": LAN, "ports": "47300-47309"}
    fake.status(aid, "wyoming_network", "running", {"save": "done", "restart": "running", "check": "pending"},
                params=params)
    a = (await nh.client.get(f"/api/host/actions/{aid}")).json()
    assert a["status"] == "running" and a["params"] == {"mode": "lan", "bind": LAN,
                                                        "ports": {"from": 47300, "to": 47309}}
    assert [s["status"] for s in a["steps"]] == ["done", "running", "pending"] and a["code"] is None
    r = await nh.client.post(f"/api/host/actions/{aid}/cancel")
    assert r.status_code == 409 and r.json()["code"] == "not_cancellable"
    assert fake.requests() == []
    fake.status(aid, "wyoming_network", "failed", {"save": "done", "restart": "done", "check": "failed"},
                params=params, code="rolled_back",
                error="Checking the ports failed: the app did not answer within 90 s — the previous settings were "
                      "restored")
    a = (await nh.client.get(f"/api/host/actions/{aid}")).json()
    assert a["code"] == "rolled_back" and a["error"].endswith("the previous settings were restored")
    v = (await nh.client.get("/api/wyoming/network")).json()
    assert v["action"]["code"] == "rolled_back" and v["last_applied"] is None and v["state"] == "unpublished"


async def test_host_actions_still_refuses_the_network_actions(nh, fake):
    ready(fake)
    for action in ("wyoming_network", "wyoming_network_check"):
        r = await nh.client.post("/api/host/actions", json={"action": action})
        assert r.status_code == 422
    assert fake.requests() == []


async def test_last_applied_survives_an_app_restart(net_settings, make_harness, fake):
    ready(fake)
    fake.status("01applied00000000000000000", "wyoming_network", "done",
                {"save": "done", "restart": "done", "check": "done"},
                params={"mode": "lan", "bind": LAN, "ports": "47300-47309"}, finished="2026-10-30T10:01:00Z")
    fake.status("01applied00000000000000001", "wyoming_network_check", "done", {"preflight": "done"},
                params={"mode": "lan", "bind": "192.168.1.51", "ports": "47300-47309"})
    h = await make_harness()                                # a fresh app process reading the same files
    v = (await h.client.get("/api/wyoming/network")).json()
    assert v["last_applied"] == {"id": "01applied00000000000000000", "bind": LAN,
                                 "ports": {"from": 47300, "to": 47309}, "at": "2026-10-30T10:01:00Z"}
    assert v["action"]["action"] == "wyoming_network_check"


async def test_start_network_refuses_bad_values_itself(nh, fake):
    from whisper_app.host import HostError
    ready(fake)
    for args in (("world", LAN, "47300-47309"), ("lan", "1.2.3.4;x", "47300-47309"), ("lan", LAN, "47300-47309;x"),
                 ("lan", LAN, "0100-0200")):
        with pytest.raises(HostError) as e:
            nh.svc.host.start_network(*args)
        assert e.value.status == 422
    assert fake.requests() == []


# ---------------------------------------------------------------- parity with worker/host-helper.sh
def test_steps_and_labels_parity_with_the_helper():
    assert STEPS["wyoming_network"] == ("save", "restart", "check")
    assert STEPS["wyoming_network_check"] == ("preflight",)
    assert steps_for("wyoming_network", "darwin") == steps_for("wyoming_network", "linux")
    for k, v in {"save": "Saving settings", "restart": "Restarting the app", "check": "Checking the ports",
                 "preflight": "Checking the settings"}.items():
        assert LABELS[k] == v and MAC_LABELS[k] == v
    path = os.path.join(HERE, "..", "..", "worker", "host-helper.sh")
    if not os.path.exists(path):
        pytest.skip("worker/ is not in this image (make helper-test checks the same parity from the shell side)")
    src = open(path, encoding="utf-8").read()
    for k in ("save", "restart", "check", "preflight"):
        assert f'{k}) echo "{LABELS[k]}"' in src
    assert 'wyoming_network) echo "save restart check"' in src and 'wyoming_network_check) echo "preflight"' in src


# ---------------------------------------------------------------- MW3 fix round
@pytest.mark.parametrize("status, docs", [("running", "none"), ("fetching", "none"), ("done", "running")])
async def test_w2_imports_and_documents_count_as_running(nh, fake, status, docs):
    ready(fake)
    nh.svc.db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at,"
                      " docs_status) VALUES('JOBW2', 'a.wav', 'link', 10, 'en', ?, 'turbo', '2026-10-30T10:00:00Z', ?)",
                      (status, docs))
    assert nh.svc.host.jobs_running() == 1
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 409 and r.json()["code"] == "jobs_running"


async def test_w3_the_queue_holds_new_jobs_while_an_apply_is_queued_or_running(nh, fake, wav):
    ready(fake)
    aid = (await post(nh, {"mode": "lan", "bind": LAN})).json()["id"]
    assert nh.svc.host.network_applying() is True
    job = await nh.upload(wav)
    for _ in range(20):
        await asyncio.sleep(0.05)
        fake.alive()
    assert (await nh.client.get(f"/api/jobs/{job['id']}")).json()["status"] == "queued"
    os.remove(os.path.join(fake.req, f"{aid}.json"))
    fake.status(aid, "wyoming_network", "done", {"save": "done", "restart": "done", "check": "done"},
                params={"mode": "lan", "bind": LAN, "ports": "47300-47309"})
    assert nh.svc.host.network_applying() is False
    nh.svc.runner.notify()
    assert (await nh.wait_status(job["id"]))["status"] == "done"


async def test_w3_a_dead_helper_never_holds_the_queue(nh, fake):
    ready(fake)
    fake.status("01stale000000000000000000a", "wyoming_network", "running", {"save": "running"},
                params={"mode": "lan", "bind": LAN, "ports": "47300-47309"})
    assert nh.svc.host.network_applying() is True
    os.remove(os.path.join(fake.dir, "alive"))
    assert nh.svc.host.network_applying() is False


async def test_wait_while_jobs_run_and_the_helper_is_busy_queues(nh, fake):
    ready(fake)
    add_running_job(nh)
    fake.status("01busy0000000000000000000c", "detect", "running", {"detect": "running"})
    r = await post(nh, {"mode": "lan", "bind": LAN, "wait": True})
    assert r.status_code == 202 and r.json()["pending"] is True


async def test_pending_held_by_a_listener_outside_the_range_says_so(nh, fake):
    ready(fake)
    r = await nh.client.post("/api/wyoming/listeners", json={"name": "Spare", "port": 47301, "enabled": False})
    lid = r.json()["id"]
    jid = add_running_job(nh)
    assert (await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 47305, "to": 47309},
                            "wait": True})).status_code == 202
    assert (await nh.client.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": True})).status_code == 200
    nh.svc.db.execute("UPDATE jobs SET status='done' WHERE id=?", (jid,))
    await nh.svc.host.tick()
    v = (await nh.client.get("/api/wyoming/network")).json()
    assert fake.requests() == [] and v["state"] == "pending"
    assert v["pending"]["blocked"] == {"code": "listeners_outside_range", "ids": [lid]}
    assert (await nh.client.post(f"/api/wyoming/listeners/{lid}/stop")).status_code == 200
    await nh.svc.host.tick()
    assert len(fake.requests()) == 1 and nh.svc.host.network_pending() is None


async def test_the_fallback_marker_is_shown(nh, fake):
    ready(fake)
    with open(os.path.join(fake.dir, "wyoming-fallback.json"), "w") as f:
        json.dump({"previous_bind": LAN, "ports": "47300-47309", "at": "2026-10-30T10:00:00Z"}, f)
    v = (await nh.client.get("/api/wyoming/network")).json()
    assert v["fallback"] == {"previous_bind": LAN, "at": "2026-10-30T10:00:00Z"}


# ---------------------------------------------------------------- MW3 delta review
async def test_delta_w1_the_queue_hold_is_released_after_its_max_age(nh, fake, monkeypatch, caplog):
    from whisper_app import host as host_mod
    ready(fake)
    fake.status("01stuck000000000000000000a", "wyoming_network", "running", {"save": "running"},
                params={"mode": "lan", "bind": LAN, "ports": "47300-47309"})
    assert nh.svc.host.network_applying() is True
    monkeypatch.setattr(host_mod, "NETWORK_HOLD_MAX_SEC", 0)
    nh.svc.host._hold_seen["01stuck000000000000000000a"] -= 1          # seen a second ago
    assert nh.svc.host.network_applying() is False
    assert nh.svc.host.network_applying() is False
    assert caplog.text.count("the job queue is released") == 1        # logged once


async def test_delta_w3_a_picked_job_not_yet_running_counts(nh, fake):
    ready(fake)
    nh.svc.db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
                      " VALUES('JOBPICKED0000001', 'a.wav', 'upload', 10, 'en', 'queued', 'turbo',"
                      " '2026-10-30T10:00:00Z')")
    nh.svc.runner.active["w-test"] = "JOBPICKED0000001"
    try:
        assert nh.svc.host.jobs_running() == 1
        r = await post(nh, {"mode": "lan", "bind": LAN})
        assert r.status_code == 409 and r.json()["code"] == "jobs_running"
    finally:
        nh.svc.runner.active.pop("w-test", None)


async def test_delta_w3_an_apply_queued_during_pick_starts_no_job():
    from whisper_app.runner import JobRunner
    state = {"hold": False, "checks": 0}

    class Store:
        def queued(self):
            return [{"id": "J1", "worker_req": None}, {"id": "J2", "worker_req": None}]

    class Pool:
        picks = 0

        async def pick(self, req, busy):
            Pool.picks += 1
            await asyncio.sleep(0)
            state["hold"] = True                                    # the apply request lands during this await
            return {"id": "w1"}, object()

    r = JobRunner(Store(), Pool(), None, None, "/tmp", 0.01, lambda: None)

    def hold():
        state["checks"] += 1
        return state["hold"]
    r.hold_fn = hold
    await r._tick()
    assert Pool.picks == 1 and r.active == {} and not r._tasks           # picked, but never started
    assert state["checks"] == 2                                           # once before the loop, once after pick
    await r._tick()
    assert Pool.picks == 1 and state["checks"] == 3                       # held: no queue scan at all


async def test_delta_s3_wait_with_a_busy_helper_and_no_jobs_queues(nh, fake):
    ready(fake)
    fake.status("01busy0000000000000000000d", "detect", "running", {"detect": "running"})
    r = await post(nh, {"mode": "lan", "bind": LAN, "wait": True})
    assert r.status_code == 202 and r.json()["pending"] is True and fake.requests() == []
    fake.status("01busy0000000000000000000d", "detect", "done", {"detect": "done"})
    await nh.svc.host.tick()
    assert len(fake.requests()) == 1


# ---------------------------------------------------------------- a live 0.0.0.0 publish (set by hand on the laptop)
async def test_live_bind_all_addresses_is_shown_and_can_be_left(net_settings, make_harness, fake):
    net_settings.wyoming_published, net_settings.wyoming_bind = "1", "0.0.0.0"
    h = await make_harness()
    ready(fake, env={"override": True, "bind": "0.0.0.0", "ports": "47300-47309"})
    v = (await h.client.get("/api/wyoming/network")).json()
    assert v["state"] == "lan" and v["bind"] == "0.0.0.0" and v["bind_all"] is True
    assert "all_addresses" in v["warnings"] and "0.0.0.0" not in [a["address"] for a in v["addresses"]]
    r = await post(h, {"mode": "lan", "bind": "0.0.0.0"})                     # never offered, never accepted
    assert r.status_code == 422 and r.json()["code"] == "invalid_bind"
    r = await post(h, {"mode": "lan", "bind": LAN})                           # to one address
    assert r.status_code == 202, r.text
    os.remove(os.path.join(fake.req, f"{r.json()['id']}.json"))
    r = await post(h, {"mode": "local"})                                      # or back to this machine only
    assert r.status_code == 202, r.text
    assert json.loads(fake.request(r.json()["id"]))["bind"] == "127.0.0.1"
