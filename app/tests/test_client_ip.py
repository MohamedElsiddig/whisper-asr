"""Q12: the real client address behind the HTTPS proxy (client_ip.py, the gate in auth.py).

The proxy (`app-tls`) is the only peer whose `X-Real-IP` is believed. Fakes only: an ASGI client with a chosen peer
address; the proxy's name is "resolved" by an injected resolver, never by DNS.
"""
import base64

import httpx
import pytest

from whisper_app.client_ip import ProxyTrust, parse_networks

PROXY = "172.20.0.5"
PASSWORD = "let-me-in-42"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def trust(extra="", resolved=(PROXY,), clock=None):
    calls = []

    def resolver(name):
        calls.append(name)
        return set(resolved)
    t = ProxyTrust(extra, resolver=resolver, clock=clock or Clock())
    t.calls = calls
    return t


# ---------------------------------------------------------------- unit
async def test_the_header_is_believed_only_from_the_proxy():
    t = trust()
    assert await t.client(PROXY, "192.168.1.60") == "192.168.1.60"
    assert await t.client("192.168.1.50", "192.168.1.60") == "192.168.1.50"        # a LAN peer can't spoof it
    assert await t.client("127.0.0.1", "192.168.1.60") == "127.0.0.1"
    assert await t.client(PROXY, None) == PROXY and await t.client(PROXY, "") == PROXY


async def test_a_header_that_is_not_an_ip_is_ignored():
    t = trust()
    for bad in ("not-an-ip", "192.168.1.60, 10.0.0.1", "192.168.1.999", "<script>", " "):
        assert await t.client(PROXY, bad) == PROXY, bad
    assert await t.client(PROXY, " 192.168.1.60 ") == "192.168.1.60"
    assert await t.client(PROXY, "::ffff:192.168.1.61") == "192.168.1.61"        # IPv4-mapped is normalised
    assert await t.client(PROXY, "2001:db8::1") == "2001:db8::1"


async def test_the_proxy_name_is_resolved_lazily_and_cached():
    clock = Clock()
    t = trust(clock=clock)
    assert t.calls == []                                   # nothing resolved until a header needs it
    await t.client("192.168.1.50", None)
    assert t.calls == []
    await t.client(PROXY, "1.2.3.4")
    await t.client(PROXY, "1.2.3.5")
    assert t.calls == ["app-tls"]                          # cached
    clock.now += 31
    await t.client(PROXY, "1.2.3.6")
    assert t.calls == ["app-tls", "app-tls"]               # re-resolved after the TTL: a recreated proxy gets a new address


async def test_a_recreated_proxy_with_a_new_address_is_followed():
    clock, answer = Clock(), {"ips": {PROXY}}
    t = ProxyTrust("", resolver=lambda name: set(answer["ips"]), clock=clock)
    assert await t.client(PROXY, "1.2.3.4") == "1.2.3.4"
    answer["ips"] = {"172.20.0.9"}
    clock.now += 31
    assert await t.client("172.20.0.9", "1.2.3.4") == "1.2.3.4"
    assert await t.client(PROXY, "1.2.3.4") == PROXY      # the old address is no longer the proxy


async def test_concurrent_requests_share_one_lookup():
    """W1: a flood of X-Real-IP requests while one lookup runs starts no second one (one resolver call)."""
    import asyncio
    import threading
    gate, calls = threading.Event(), []

    def slow(name):
        calls.append(name)
        gate.wait(5)
        return {PROXY}
    t = ProxyTrust("", resolver=slow, clock=Clock())
    tasks = [asyncio.create_task(t.client(PROXY, f"192.168.1.{i}")) for i in range(1, 40)]
    await asyncio.sleep(0.05)                              # one lookup in flight, everybody else waiting on it
    assert calls == ["app-tls"]
    gate.set()
    assert await asyncio.gather(*tasks) == [f"192.168.1.{i}" for i in range(1, 40)]
    assert calls == ["app-tls"]


async def test_a_cancelled_first_lookup_does_not_block_the_next_one_for_a_ttl():
    """A request cancelled inside the first lookup must not leave the cache 'fresh' and empty for 30 s."""
    import asyncio
    import threading
    gate, calls = threading.Event(), []

    def slow(name):
        calls.append(name)
        if len(calls) == 1:
            gate.wait(5)
        return {PROXY}
    t = ProxyTrust("", resolver=slow, clock=Clock())
    task = asyncio.create_task(t.client(PROXY, "192.168.1.9"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()
    assert await t.client(PROXY, "192.168.1.9") == "192.168.1.9"     # second lookup ran and the proxy is trusted
    assert len(calls) == 2


async def test_a_failed_or_empty_lookup_keeps_the_last_good_set_and_retries_soon():
    """W2: the proxy stays trusted through a DNS blip; the retry comes after the short negative TTL, not 30 s."""
    clock, answer, calls = Clock(), {"v": {PROXY}}, []

    def resolver(name):
        calls.append(name)
        if answer["v"] is None:
            raise RuntimeError("dns down")
        return set(answer["v"])
    t = ProxyTrust("", resolver=resolver, clock=clock)
    assert await t.client(PROXY, "1.2.3.4") == "1.2.3.4"
    for blip in (set(), None):
        answer["v"] = blip
        clock.now += 31
        assert await t.client(PROXY, "1.2.3.4") == "1.2.3.4"       # lookup failed/empty: still trusted
        n = len(calls)
        await t.client(PROXY, "1.2.3.4")
        assert len(calls) == n                                     # no storm: not retried inside the short TTL
        clock.now += 6
        await t.client(PROXY, "1.2.3.4")
        assert len(calls) == n + 1                                 # retried soon (RETRY_TTL_SEC), not after 30 s
    answer["v"] = {"172.20.0.9"}
    clock.now += 6
    assert await t.client("172.20.0.9", "1.2.3.4") == "1.2.3.4"    # recovered: the new address replaces the old
    assert await t.client(PROXY, "1.2.3.4") == PROXY


async def test_nothing_resolves_means_nobody_is_trusted():
    t = ProxyTrust("", resolver=lambda name: set())
    assert await t.client(PROXY, "1.2.3.4") == PROXY


def test_the_default_resolver_never_raises_outside_a_compose_network():
    assert ProxyTrust._resolve("proxy-that-does-not-exist.invalid") == set()


async def test_explicit_addresses_and_cidrs(caplog):
    t = trust("10.0.0.7, 172.30.0.0/16 ; bogus, ::1", resolved=())
    assert await t.client("10.0.0.7", "1.2.3.4") == "1.2.3.4"
    assert await t.client("172.30.9.9", "1.2.3.4") == "1.2.3.4"
    assert await t.client("10.0.0.8", "1.2.3.4") == "10.0.0.8"
    assert await t.client("::1", "1.2.3.4") == "1.2.3.4"
    assert "bogus" in caplog.text and len(parse_networks("a,b,,")) == 0


# ---------------------------------------------------------------- the gate
def peer(app, ip=PROXY, real=None, basic=None):
    headers = {}
    if real:
        headers["x-real-ip"] = real
    if basic:
        headers["authorization"] = "Basic " + base64.b64encode(f":{basic}".encode()).decode()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 40000)),
                             base_url=f"http://{ip}:9000", headers=headers)


@pytest.fixture
async def gate(settings, make_harness, monkeypatch):
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    settings.auth_trust_loopback = True
    settings.auth_pbkdf2_iterations = 1000
    settings.trusted_proxy_ips = PROXY
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    return h


async def fail(app, n, ip=PROXY, real=None, key=None):
    codes = []
    async with peer(app, ip, real) as c:
        for _ in range(n):
            codes.append((await c.get("/api/health", headers={"authorization": "Basic " +
                          base64.b64encode(b":wrong-password").decode()})).status_code)
    return codes


async def test_two_clients_behind_the_proxy_are_counted_separately(gate):
    h = gate
    assert await fail(h.app, 10, real="192.168.1.60") == [401] * 10
    async with peer(h.app, real="192.168.1.60") as c:
        assert (await c.get("/api/health")).status_code == 429                   # the first client is locked out
    async with peer(h.app, real="192.168.1.61") as c:
        assert (await c.get("/api/health")).status_code == 401                   # the second is not (a plain 401)
    async with peer(h.app, real="192.168.1.61", basic=PASSWORD) as c:
        assert (await c.get("/api/health")).status_code == 200                   # and can sign in
    async with peer(h.app, real="192.168.1.60", basic=PASSWORD) as c:
        assert (await c.get("/api/health")).status_code == 429                   # even with the right password
    assert h.svc.auth.locked("192.168.1.60") and not h.svc.auth.locked("192.168.1.61")
    assert not h.svc.auth.locked(PROXY)                                          # nothing was counted on the proxy itself


async def test_without_the_header_the_proxy_address_is_the_client(gate):
    h = gate
    await fail(h.app, 10)
    assert h.svc.auth.locked(PROXY)


async def test_a_spoofed_header_from_a_non_proxy_peer_is_ignored(gate):
    h = gate
    victim = "192.168.1.70"
    codes = []
    async with peer(h.app, ip="192.168.1.50") as c:
        for i in range(10):                                  # rotating X-Real-IP does not dodge the lockout...
            r = await c.get("/api/health", headers={"x-real-ip": f"10.9.9.{i}",
                            "authorization": "Basic " + base64.b64encode(b":wrong-password").decode()})
            codes.append(r.status_code)
        assert codes == [401] * 10
        assert (await c.get("/api/health", headers={"x-real-ip": "10.9.9.99"})).status_code == 429
    assert h.svc.auth.locked("192.168.1.50")
    # ...and it can't frame somebody else either: the victim's counter is untouched
    async with peer(h.app, ip="192.168.1.50", real=victim) as c:
        await c.get("/api/health", headers={"authorization": "Basic " + base64.b64encode(b":x-wrong").decode()})
    assert not h.svc.auth.locked(victim)
    async with peer(h.app, ip=victim, basic=PASSWORD) as c:
        assert (await c.get("/api/health")).status_code == 200


async def test_the_proxy_can_never_make_a_remote_caller_loopback(gate):
    h = gate
    async with peer(h.app, real="127.0.0.1") as c:
        assert (await c.get("/api/health")).status_code == 401           # X-Real-IP: 127.0.0.1 is not the loopback trust
    async with peer(h.app, ip="127.0.0.1", real="192.168.1.60") as c:
        assert (await c.get("/api/health")).status_code == 200           # the TCP peer decides, as before


async def test_the_pairing_code_limit_counts_per_real_client(gate):
    h = gate
    body = {"code": "AAAA-BBBB", "device": {"name": "Mac", "client": "mac/1.0"}}
    async with peer(h.app, real="192.168.1.60") as c:
        assert [(await c.post("/v1/dictate/pair", json=body)).status_code for _ in range(30)] == [401] * 30
        assert (await c.post("/v1/dictate/pair", json=body)).status_code == 429
    async with peer(h.app, real="192.168.1.61") as c:
        assert (await c.post("/v1/dictate/pair", json=body)).status_code == 401
    async with peer(h.app, ip="192.168.1.50", real="192.168.1.62") as c:          # a spoofed header from the LAN
        for _ in range(30):
            await c.post("/v1/dictate/pair", json=body)
        assert (await c.post("/v1/dictate/pair", json={**body, "code": "AAAA-CCCC"},
                             headers={"x-real-ip": "192.168.1.63"})).status_code == 429


async def test_the_worker_pairing_limit_counts_per_real_client_too(gate):
    h = gate
    async with peer(h.app, real="192.168.1.60") as c:
        for _ in range(30):
            await c.post("/api/worker/pair", json={"code": "AAAA-BBBB"})
        assert (await c.post("/api/worker/pair", json={"code": "AAAA-BBBB"})).status_code == 429
    async with peer(h.app, real="192.168.1.61") as c:
        assert (await c.post("/api/worker/pair", json={"code": "AAAA-BBBB"})).status_code == 401


async def test_the_app_tls_service_name_is_trusted_by_default(settings, make_harness, monkeypatch):
    """No TRUSTED_PROXY_IPS: the compose service name is what identifies the proxy (resolver injected)."""
    from whisper_app import client_ip
    monkeypatch.setattr(client_ip.ProxyTrust, "_resolve", staticmethod(lambda name: {PROXY} if name == "app-tls" else set()))
    settings.auth_trust_loopback = True
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    await fail(h.app, 10, real="192.168.1.60")
    assert h.svc.auth.locked("192.168.1.60") and not h.svc.auth.locked(PROXY)
