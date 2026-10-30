"""QA (P10 MW3, independent verification): cases test_wyoming_network.py does not cover — wait-and-apply edges
(a real queued job, the waiting change surviving an app restart, a listener enabled outside the new range while it
waits, wait=True with nothing running), Turn off keeping the running range, a running dry run being cancellable,
and the address list never offering 0.0.0.0 / broadcast / multicast. Fake helper files only: no real helper, .env
or container."""
import json
import os

from whisper_app import wyoming_network as wn

from test_wyoming_network import LAN, add_running_job, fake, nh, net_settings, post, ready  # noqa: F401 (fixtures)


# ---------------------------------------------------------------- addresses: never 0.0.0.0, broadcast, multicast
def test_addresses_never_offer_unspecified_broadcast_or_multicast():
    rows = wn.addresses({"interfaces": [
        {"address": "0.0.0.0", "iface": "eth2", "kind": "ethernet", "default": True},
        {"address": "255.255.255.255", "iface": "eth3", "kind": "ethernet"},
        {"address": "224.0.0.251", "iface": "eth4", "kind": "ethernet"},
        {"address": LAN, "iface": "wlp3s0", "kind": "wifi"}]})
    offered = [r["address"] for r in rows if r["usable"]]
    assert offered == [LAN], rows                      # design #56b: 0.0.0.0 is never offered
    assert [r["address"] for r in rows if r["recommended"]] == [LAN]


# ---------------------------------------------------------------- wait-and-apply
async def test_a_real_queued_job_does_not_block(nh, fake):
    ready(fake)
    nh.svc.db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
                      " VALUES('JOBQUEUED0000001', 'a.wav', 'upload', 10, 'en', 'queued', 'turbo',"
                      " '2026-10-30T10:00:00Z')")
    assert nh.svc.host.jobs_running() == 0
    r = await post(nh, {"mode": "lan", "bind": LAN})
    assert r.status_code == 202 and "id" in r.json()


async def test_wait_with_nothing_running_applies_at_once(nh, fake):
    ready(fake)
    r = await post(nh, {"mode": "lan", "bind": LAN, "wait": True})
    assert r.status_code == 202 and r.json().get("id") and not r.json().get("pending")
    assert len(fake.requests()) == 1 and nh.svc.host.network_pending() is None


async def test_dropped_pending_never_starts(nh, fake):
    ready(fake)
    jid = add_running_job(nh)
    assert (await post(nh, {"mode": "lan", "bind": LAN, "wait": True})).status_code == 202
    assert (await nh.client.delete("/api/wyoming/network/pending")).status_code == 204
    nh.svc.db.execute("UPDATE jobs SET status='done' WHERE id=?", (jid,))
    await nh.svc.host.tick()
    assert fake.requests() == []


async def test_pending_survives_an_app_restart_and_starts_once(net_settings, make_harness, fake):
    ready(fake)
    h1 = await make_harness()
    jid = add_running_job(h1)
    assert (await post(h1, {"mode": "lan", "bind": LAN, "wait": True})).status_code == 202
    h1.svc.db.execute("UPDATE jobs SET status='done' WHERE id=?", (jid,))
    assert h1.svc.host.network_pending() is not None and fake.requests() == []
    h2 = await make_harness()                               # a fresh app process on the same data dir (its own
    await h2.svc.host.tick()                                # background tick may already have started it)
    await h2.svc.host.tick()
    await h1.svc.host.tick()                                # the old process ticking too must not double it
    assert len(fake.requests()) == 1 and h2.svc.host.network_pending() is None


async def test_pending_rechecks_listeners_enabled_while_it_waited(nh, fake):
    """A listener enabled (inside the *running* range) after the change was queued would stop working once the
    waiting change moves the range: the waiting change must not start blindly (bug if it does)."""
    ready(fake)
    r = await nh.client.post("/api/wyoming/listeners", json={"name": "Spare", "port": 47301, "enabled": False})
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    jid = add_running_job(nh)
    r = await post(nh, {"mode": "lan", "bind": LAN, "ports": {"from": 47305, "to": 47309}, "wait": True})
    assert r.status_code == 202 and r.json()["pending"] is True
    r = await nh.client.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": True})
    assert r.status_code == 200, r.text
    nh.svc.db.execute("UPDATE jobs SET status='done' WHERE id=?", (jid,))
    await nh.svc.host.tick()
    started = [json.loads(fake.request(a)) for a in fake.requests()]
    assert started == [], f"the waiting change started although listener {lid} (:47301) is now outside 47305-47309"


# ---------------------------------------------------------------- Turn off, dry-run cancel
async def test_turn_off_keeps_the_running_range(net_settings, make_harness, fake):
    net_settings.wyoming_published, net_settings.wyoming_bind = "1", LAN
    h = await make_harness()
    ready(fake, env={"override": True, "bind": LAN, "ports": "47300-47309"})
    r = await post(h, {"mode": "local"})
    assert r.status_code == 202, r.text
    assert json.loads(fake.request(r.json()["id"])) == {"id": r.json()["id"], "action": "wyoming_network",
                                                        "mode": "local", "bind": "127.0.0.1", "ports": "47300-47309"}


async def test_a_running_dry_run_can_be_cancelled(nh, fake):
    ready(fake)
    aid = (await post(nh, {"mode": "lan", "bind": LAN, "check_only": True})).json()["id"]
    os.remove(os.path.join(fake.req, f"{aid}.json"))
    fake.status(aid, "wyoming_network_check", "running", {"preflight": "running"},
                params={"mode": "lan", "bind": LAN, "ports": "47300-47309"})
    r = await nh.client.post(f"/api/host/actions/{aid}/cancel")
    assert r.status_code == 202, r.text
