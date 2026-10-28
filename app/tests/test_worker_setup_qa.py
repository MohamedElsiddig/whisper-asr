"""Independent QA for #50 S1 (worker_setup.py): the paths test_worker_setup.py does not cover.

Added by qa-engineer, 2026-10-28. Nothing here changes production code; the deterministic clock tests the TTL
boundary without waiting 30 minutes, and the per-address test uses two ASGI client addresses.
"""

import httpx
import pytest

from whisper_app import worker_setup

LAN = "http://192.168.1.50:8010"


class Clock:
    """Stands in for the `time` module inside worker_setup only (asyncio keeps the real clock)."""

    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def time(self) -> float:
        return self.now


@pytest.fixture
def lan(monkeypatch):
    """The app published on the LAN (`APP_BIND=0.0.0.0`), which is what the wizard needs."""
    monkeypatch.setenv("APP_BIND", "0.0.0.0")


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(worker_setup, "time", c)
    return c


async def new_setup(h, name=None, target="nvidia"):
    r = await h.client.post("http://192.168.1.50:8010/api/workers/setup",
                            json={"target": target, **({"name": name} if name else {})})
    assert r.status_code == 201, r.text
    return r.json()


async def pair_with(h, body, headers=None, ip=None):
    if ip:
        transport = httpx.ASGITransport(app=h.app, client=(ip, 4444))
        async with httpx.AsyncClient(transport=transport, base_url=LAN) as c:
            return await c.post("/api/worker/pair", json=body, headers=headers or {})
    return await h.client.post(f"{LAN}/api/worker/pair", json=body, headers=headers or {})


# --- the clock / TTL -------------------------------------------------------------------------------------------
async def test_the_code_ttl_is_exactly_thirty_minutes(h, lan, clock):
    setup = await new_setup(h)
    s = h.app.state.worker_setup.get(setup["id"])
    assert s.expires_at - s.created == pytest.approx(worker_setup.CODE_TTL_S) == 1800
    # 1 ms before expiry the code still pairs
    clock.now = s.expires_at - 0.001
    assert (await pair_with(h, {"code": setup["code"], "phase": "checking"})).status_code == 200

    second = await new_setup(h)
    s2 = h.app.state.worker_setup.get(second["id"])
    clock.now = s2.expires_at          # exactly at expiry: dead
    r = await pair_with(h, {"code": second["code"], "phase": "checking"})
    assert r.status_code == 401 and "expired" in r.json()["error"]


async def test_progress_says_expired_only_while_waiting(h, lan, clock):
    setup = await new_setup(h)
    s = h.app.state.worker_setup.get(setup["id"])
    clock.now = s.expires_at + 1
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "expired" and p["expires_in_s"] == 0
    assert p["error"] and "print a new command" in p["error"]


# --- the rate limiter is per address ---------------------------------------------------------------------------
async def test_the_pair_limit_is_per_address_not_global(h, lan):
    first_ip = "192.168.1.60"
    for _ in range(worker_setup.PAIR_LIMIT):
        assert (await pair_with(h, {"code": "NOPE-0000"}, ip=first_ip)).status_code == 401
    assert (await pair_with(h, {"code": "NOPE-0000"}, ip=first_ip)).status_code == 429
    # another machine on the same LAN is not punished for it
    r = await pair_with(h, {"code": "NOPE-0000"}, ip="192.168.1.61")
    assert r.status_code == 401, r.text


async def test_token_reports_are_not_counted_but_the_code_path_still_is(h, lan):
    """W1 (2026-10-28, QA): a real install ticks ~1/s for minutes, so its issued token must not spend the code's
    budget — the earlier rule (a paired agent is counted too) 429'd a healthy 4-minute download at 30 s.
    A wrong token is still counted, so guessing stays as expensive as guessing a code.
    """
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "checking"})).json()["token"]
    for _ in range(worker_setup.PAIR_LIMIT * 2):
        assert (await pair_with(h, {"phase": "downloading", "pct": 40},
                                {"X-Worker-Token": token})).status_code == 200
    # 60 valid reports spent nothing: the code path keeps its whole budget, minus the successful pair
    for _ in range(worker_setup.PAIR_LIMIT - 1):
        assert (await pair_with(h, {"code": "NOPE-0000"})).status_code == 401
    assert (await pair_with(h, {"code": "NOPE-0000"})).status_code == 429
    # and an *unknown* token is counted like a code (another address, its own budget)
    for _ in range(worker_setup.PAIR_LIMIT):
        r = await pair_with(h, {"phase": "installing"}, {"X-Worker-Token": "not-a-token"},
                            ip="192.168.1.61")
        assert r.status_code == 401
    r = await pair_with(h, {"phase": "installing"}, {"X-Worker-Token": "not-a-token"}, ip="192.168.1.61")
    assert r.status_code == 429


# --- payload hygiene -------------------------------------------------------------------------------------------
async def test_a_heartbeat_updates_machine_and_log_but_not_the_phase(h, lan):
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "starting"})).json()["token"]
    r = await pair_with(h, {"machine": {"hostname": "gpu-box", "os": "Linux"}, "log": ["still working"]},
                        {"X-Worker-Token": token})
    assert r.status_code == 200
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "starting" and p["step"] == 3
    assert p["machine"]["hostname"] == "gpu-box" and p["log_tail"][-1] == "still working"


async def test_pct_outside_0_100_is_ignored_not_clamped(h, lan):
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "downloading"})).json()["token"]
    for bad in (101, -1):
        await pair_with(h, {"phase": "downloading", "pct": bad}, {"X-Worker-Token": token})
        p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
        assert p["pct"] is None
    await pair_with(h, {"phase": "downloading", "pct": 42}, {"X-Worker-Token": token})
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["pct"] == 42


async def test_log_lines_are_one_line_capped_and_control_free(h, lan):
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "installing"})).json()["token"]
    hostile = "a\tb\x00c\x1b[31m" + "x" * 400
    await pair_with(h, {"phase": "installing", "log": [hostile]}, {"X-Worker-Token": token})
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    line = p["log_tail"][-1]
    assert len(line) <= worker_setup.MAX_LINE
    assert not any(ord(ch) < 32 for ch in line)
    assert "\t" not in line and "\x1b" not in line


async def test_the_issued_token_crosses_the_wire_once(h, lan):
    setup = await new_setup(h)
    first = (await pair_with(h, {"code": setup["code"], "phase": "checking"})).json()
    assert first.get("token")
    later = (await pair_with(h, {"phase": "installing"}, {"X-Worker-Token": first["token"]})).json()
    assert "token" not in later and first["token"] not in str(later)


async def test_codes_are_unique_readable_and_always_uppercase():
    seen = {worker_setup.new_code() for _ in range(300)}
    assert len(seen) == 300
    for code in seen:
        word, tail = code.split("-")
        assert len(word) == 4 and len(tail) == 4
        assert code == code.upper()
        assert not set("IO") & set(word)
        assert not set("01") & set(tail)


# --- the store is supposed to be bounded -----------------------------------------------------------------------
async def test_the_setup_store_stays_bounded_with_many_waiting_setups(h, lan):
    """D2 (found by QA 2026-10-28, fixed): the store prunes *waiting* setups too, not only finished ones."""
    for _ in range(worker_setup.MAX_SETUPS + 5):
        await new_setup(h)
    live = h.app.state.worker_setup._setups
    assert len(live) <= worker_setup.MAX_SETUPS, (
        f"{len(live)} waiting setups kept: MAX_SETUPS does not prune a setup that is still waiting")


# --- a finished setup is terminal ------------------------------------------------------------------------------
async def test_a_cancelled_setup_cannot_be_completed_by_a_ready_report(h, lan):
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "checking"})).json()["token"]
    await h.client.post(f"{LAN}/api/workers/setup/{setup['id']}/cancel")
    r = await pair_with(h, {"phase": "ready", "url": "http://192.168.1.60:9000"}, {"X-Worker-Token": token})
    assert r.status_code == 409
    assert (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()["phase"] == "cancelled"
    urls = [w["url"] for w in (await h.client.get("/api/workers")).json()["workers"]]
    assert "http://192.168.1.60:9000/v1" not in urls


async def test_a_failed_setup_is_not_pushed_backwards_by_a_stale_report(h, lan):
    """D3 (found by QA 2026-10-28, fixed): `failed` is terminal, so a later report cannot reopen it."""
    setup = await new_setup(h)
    token = (await pair_with(h, {"code": setup["code"], "phase": "checking"})).json()["token"]
    await pair_with(h, {"phase": "failed", "error": "no GPU"}, {"X-Worker-Token": token})
    await pair_with(h, {"phase": "starting"}, {"X-Worker-Token": token})
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "failed" and p["error"] == "no GPU"
