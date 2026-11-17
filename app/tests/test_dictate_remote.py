"""Item 6: Whisper Dictate against a remote server (docs/API-CONTRACT.md "P8.1 — Remote server for Whisper Dictate").

State read, pairing codes, self-unpair, the gate's exact exemption, no secret in logs or bodies, the TLS fingerprint
reader and the shared vectors in dictate/testdata. Fakes only: the fake worker, no LM Studio, no provider keys.
"""
import base64
import hashlib
import json
import logging
import posixpath
import re
import subprocess
from pathlib import Path

import httpx
import pytest
import yaml

from whisper_app import api_keys as ak
from whisper_app import dictate_remote as dr
from whisper_app import tls_info
from whisper_app.auth import AccessAuthMiddleware

PASSWORD = "let-me-in-42"
CODE_RE = re.compile(r"^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$")
DEVICE = {"name": "Studio Mac", "client": "mac/0.2.0"}
LM_TOKEN = "lm-studio-secret-token-4711"


def shared(name: str) -> Path:
    """dictate/testdata/<name>: baked into the app image at /app/dictate/testdata, or the checkout's own."""
    here = Path(__file__).resolve()
    for root in (here.parents[1], here.parents[2]):
        p = root / "dictate" / "testdata" / name
        if p.exists():
            return p
    raise FileNotFoundError(name)


def lan(app, ip="192.168.1.50", key=None, basic=None, headers=None):
    h = dict(headers or {})
    if key:
        h["authorization"] = f"Bearer {key}"
    if basic:
        h["authorization"] = "Basic " + base64.b64encode(f":{basic}".encode()).decode()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 40000)),
                             base_url=f"http://{ip}:9000", headers=h)


def loop(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 40000)),
                             base_url="http://127.0.0.1:9000")


@pytest.fixture
async def locked(settings, make_harness, monkeypatch):
    """An app with an access password, no loopback trust, published beyond loopback (so a pairing code can be made)."""
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    return h


async def make_code(h, **kw) -> dict:
    async with lan(h.app, basic=PASSWORD) as admin:
        r = await admin.post("/api/dictate/pairings", json=kw)
    assert r.status_code == 201, r.text
    return r.json()


async def pair(h, code, device=DEVICE, ip="192.168.1.60", prefix="/v1"):
    async with lan(h.app, ip=ip) as c:
        return await c.post(f"{prefix}/dictate/pair", json={"code": code, "device": device})


# ------------------------------------------------------------------ GET /v1/dictate/state
STATE_KEYS = {"app", "auth", "worker", "vocabulary", "text_model", "gpu_share", "assistant", "preview", "history", "jobs"}


async def test_state_body_matches_the_contract(h):
    r = await h.client.get("/v1/dictate/state")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == STATE_KEYS
    assert body["app"]["name"] == "Whisper ASR" and body["app"]["version"]
    assert set(body["worker"]) == {"online", "model", "loaded_model"}
    assert set(body["vocabulary"]) == {"on", "budget", "terms"}
    assert body["gpu_share"]["policy"] in ("off", "smart", "always")
    assert isinstance(body["assistant"]["enabled"], bool) and isinstance(body["preview"]["enabled"], bool)
    assert body["history"] == {"enabled": True}
    assert body["text_model"]["source"] and "sources" in body["text_model"]
    assert (await h.client.get("/openai/v1/dictate/state")).json()["app"] == body["app"]


async def test_state_jobs_default_worker(h):
    assert (await h.client.get("/v1/dictate/state")).json()["jobs"] == {"default_worker": None}
    h.svc.db.set_setting("job_default_worker", "gone")                  # stale id: still none
    assert (await h.client.get("/v1/dictate/state")).json()["jobs"]["default_worker"] is None
    w = h.svc.workers.default()
    h.svc.db.set_setting("job_default_worker", w["id"])
    assert (await h.client.get("/v1/dictate/state")).json()["jobs"]["default_worker"] == {"name": w["name"], "cloud": False}
    c = h.svc.workers.create(name="Groq", kind="openai_compatible", url="https://api.groq.com/openai/v1",
                             token="gsk_TEST0123456789abcdefghijklmnop", model="whisper-large-v3-turbo")
    h.svc.db.set_setting("job_default_worker", c["id"])
    assert (await h.client.get("/v1/dictate/state")).json()["jobs"]["default_worker"] == {"name": "Groq", "cloud": True}


async def test_state_vocabulary_is_the_api_vocabulary_shape(h):
    await h.client.post("/api/vocabulary", json={"term": "Whisper"})
    await h.client.post("/api/vocabulary", json={"term": "Hidden", "enabled": False})
    state = (await h.client.get("/v1/dictate/state")).json()["vocabulary"]
    api = (await h.client.get("/api/vocabulary")).json()
    assert state["on"] is api["on"] and state["budget"] == api["budget"]
    assert {t["term"]: t["enabled"] for t in state["terms"]} == {"Whisper": True, "Hidden": False}
    assert all(set(t) == {"term", "enabled"} for t in state["terms"])


async def test_state_reads_cached_values_only_no_probe(h, monkeypatch):
    await h.client.get("/api/health")
    calls_before = len(h.worker.calls)

    async def boom(*a, **k):
        raise AssertionError("the state read must not probe anything")
    for name in ("health", "text_generate", "detect_language"):
        if hasattr(h.worker, name):
            monkeypatch.setattr(h.worker, name, boom)
    monkeypatch.setattr(h.svc.gpu_share, "state", boom)
    monkeypatch.setattr(h.svc.gpu_share, "lm_models", boom)
    r = await h.client.get("/v1/dictate/state")
    assert r.status_code == 200 and len(h.worker.calls) == calls_before


async def test_state_switches_follow_the_console(h):
    await h.client.put("/api/settings", json={"dictation_history": False, "dictation_live_preview": False})
    await h.client.put("/api/dictation/assistant", json={"enabled": False})
    await h.client.put("/api/gpu-share", json={"policy": "always"})
    body = (await h.client.get("/v1/dictate/state")).json()
    assert body["history"]["enabled"] is False and body["preview"]["enabled"] is False
    assert body["assistant"]["enabled"] is False and body["gpu_share"]["policy"] == "always"


async def test_state_auth_via_each_kind(settings, make_harness):
    settings.auth_trust_loopback = True
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    # open server, a LAN caller: no password, nothing required
    async with lan(h.app) as c:
        a = (await c.get("/v1/dictate/state")).json()["auth"]
    assert a == {"via": "open", "key": None, "can_change_settings": True}
    # loopback
    a = (await h.client.get("/v1/dictate/state")).json()["auth"]
    assert a == {"via": "loopback", "key": None, "can_change_settings": True}
    # password set: the password, then a key
    h.svc.auth.set_password(PASSWORD)
    item, key = h.svc.api_keys.create("Studio key", ["v1"])
    async with lan(h.app, basic=PASSWORD) as c:
        a = (await c.get("/v1/dictate/state")).json()["auth"]
    assert a == {"via": "password", "key": None, "can_change_settings": True}
    async with lan(h.app, key=key) as c:
        a = (await c.get("/v1/dictate/state")).json()["auth"]
    assert a == {"via": "key", "key": {"id": item["id"], "name": "Studio key", "prefix": item["prefix"]},
                 "can_change_settings": False}
    # a key with no password at all (only "Require a key" is on): the console is open, so it can change settings
    h.svc.auth.clear_password()
    h.svc.api_keys.set_required("v1", True)
    async with lan(h.app, key=key) as c:
        a = (await c.get("/v1/dictate/state")).json()["auth"]
    assert a["via"] == "key" and a["can_change_settings"] is True


async def test_state_carries_no_secret_hash_or_token(locked):
    h = locked
    item, key = h.svc.api_keys.create("Studio key", ["v1"])
    async with loop(h.app) as c:                          # a loopback console call stores a text-model token
        h.svc.auth.clear_password()
        r = await c.put("/api/textmodel", json={"source": "lmstudio", "lmstudio_token": LM_TOKEN})
        assert r.status_code == 200, r.text
    h.svc.auth.set_password(PASSWORD)
    async with lan(h.app, key=key) as c:
        r = await c.get("/v1/dictate/state")
    assert r.status_code == 200
    text = r.text
    for secret in (key, key.split("_", 2)[2], hash_of(key), PASSWORD, LM_TOKEN):
        assert secret not in text
    body = r.json()
    assert body["text_model"]["lmstudio_token_set"] is True        # only the fact that one is saved
    low = text.lower()
    assert "key_hash" not in low and "api_key" not in low and "authorization" not in low


def hash_of(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def test_state_401_when_the_gate_refuses(locked):
    async with lan(locked.app) as c:
        r = await c.get("/v1/dictate/state")
        assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"
    async with lan(locked.app, key="wak_aaaaaaaa_" + "A" * 43) as c:
        assert (await c.get("/v1/dictate/state")).status_code == 401


# ------------------------------------------------------------------ the console side of pairing
async def test_pairing_create_poll_cancel(locked):
    h = locked
    body = await make_code(h, name="Studio Mac")
    assert CODE_RE.match(body["code"]) and body["expires_in_s"] == 600
    assert set(body) == {"id", "code", "expires_at", "expires_in_s", "app_url", "plain_http", "tls", "note"}
    assert body["app_url"] == "http://192.168.1.50:9000" and body["plain_http"] is True and body["tls"] is None
    async with lan(h.app, basic=PASSWORD) as admin:
        poll = await admin.get(f"/api/dictate/pairings/{body['id']}")
        assert poll.json() == {"id": body["id"], "status": "waiting", "expires_at": body["expires_at"], "device": None}
        assert body["code"] not in poll.text and poll.headers["cache-control"] == "no-store"
        c1 = await admin.delete(f"/api/dictate/pairings/{body['id']}")
        c2 = await admin.delete(f"/api/dictate/pairings/{body['id']}")        # idempotent
        assert c1.status_code == c2.status_code == 200 and c2.json()["status"] == "cancelled"
        assert (await admin.get("/api/dictate/pairings/nope")).status_code == 404
    r = await pair(h, body["code"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "bad_code"        # a cancelled code is dead


async def test_pairing_console_routes_need_the_password_and_the_same_origin(locked):
    h = locked
    _, key = h.svc.api_keys.create("a key", ["v1"])
    async with lan(h.app) as c:
        assert (await c.post("/api/dictate/pairings", json={})).status_code == 401
    async with lan(h.app, key=key) as c:                                    # no key opens the console
        assert (await c.post("/api/dictate/pairings", json={})).status_code == 401
        assert (await c.get("/api/tls")).status_code == 401
    async with lan(h.app, basic=PASSWORD, headers={"origin": "http://evil.example"}) as c:
        r = await c.post("/api/dictate/pairings", json={})
        assert r.status_code == 403 and r.json()["code"] == "cross_origin"


async def test_pairing_app_url_rules(settings, make_harness, monkeypatch):
    h = await make_harness()
    monkeypatch.setenv("APP_BIND", "127.0.0.1")
    r = await h.client.post("/api/dictate/pairings", json={})
    assert r.status_code == 409                                              # loopback-only bind, no proxy
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    assert (await h.client.post("/api/dictate/pairings", json={})).status_code == 409    # a loopback Host
    async with lan(h.app) as c:
        assert (await c.post("/api/dictate/pairings", json={"name": 5})).status_code == 422
        r = await c.post("/api/dictate/pairings", json={})
        assert r.json()["app_url"] == "http://192.168.1.50:9000"
        r = await c.post("/api/dictate/pairings", json={}, headers={"x-forwarded-host": "gpu-laptop.local:8443",
                                                                    "x-forwarded-proto": "https"})
        assert r.json()["app_url"] == "https://gpu-laptop.local:8443" and r.json()["plain_http"] is False


async def test_pairing_response_carries_the_tls_fingerprint(settings, make_harness, monkeypatch, tmp_path):
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    pin = base64.b64encode(hashlib.sha256(b"x").digest()).decode()
    pub = Path(settings.tls_public_dir)
    pub.mkdir(parents=True)
    (pub / "spki_sha256").write_text(pin + "\n")
    h = await make_harness()
    async with lan(h.app) as c:
        body = (await c.post("/api/dictate/pairings", json={})).json()
    assert body["tls"] == {"spki_sha256": pin, "short": tls_info.short(pin)}


async def test_at_most_five_live_pairings_and_the_oldest_goes(locked):
    h = locked
    first = await make_code(h)
    for _ in range(5):
        await make_code(h)
    store = h.app.state.dictate_pairings
    assert len(store._items) <= dr.MAX_PAIRINGS
    r = await pair(h, first["code"])
    assert r.status_code == 401                                              # evicted: its code died with it


# ------------------------------------------------------------------ POST /v1/dictate/pair
async def test_pair_creates_a_v1_key_and_the_state_opens_with_it(locked):
    h = locked
    made = await make_code(h)
    events = record_topics(h)
    r = await pair(h, made["code"])
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"key", "key_id", "name", "scopes", "app"} and body["app"]["version"]
    assert body["name"] == "Whisper Dictate — Studio Mac" and body["scopes"] == ["v1"]
    assert ak.KEY_RE.match(body["key"]) and "api_keys" in events
    # the key works on /v1 and nowhere on /api
    async with lan(h.app, key=body["key"]) as c:
        assert (await c.get("/v1/dictate/state")).json()["auth"]["key"]["id"] == body["key_id"]
        assert (await c.get("/api/health")).status_code == 401
    # the console's key list shows it as paired; the secret is nowhere
    async with lan(h.app, basic=PASSWORD) as admin:
        rows = (await admin.get("/api/keys")).json()["keys"]
        row = next(k for k in rows if k["id"] == body["key_id"])
        poll = (await admin.get(f"/api/dictate/pairings/{made['id']}")).json()
    assert row["paired"] == {"device": "Studio Mac", "client": "mac/0.2.0"} and row["scopes"] == ["v1"]
    assert poll["status"] == "paired" and poll["device"] == {"name": "Studio Mac", "key_id": body["key_id"]}
    assert body["key"] not in json.dumps(rows) + json.dumps(poll)


async def test_pair_on_the_openai_prefix_and_the_code_is_case_and_space_tolerant(locked):
    made = await make_code(locked)
    r = await pair(locked, f"  {made['code'].lower()} ", prefix="/openai/v1")
    assert r.status_code == 201


async def test_a_code_is_single_use(locked):
    made = await make_code(locked)
    assert (await pair(locked, made["code"])).status_code == 201
    r = await pair(locked, made["code"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "code_used"
    assert len([k for k in locked.svc.api_keys.list() if k["paired"]]) == 1


@pytest.mark.parametrize("code", ["", "NOPE", "AAAA-BBBB", "kite-7m42-x", 12345, None, ["A"]])
async def test_an_unknown_or_malformed_code_is_401_bad_code(locked, code):
    r = await pair(locked, code)
    assert r.status_code == 401 and r.json()["error"]["code"] == "bad_code"


async def test_an_expired_code_is_dead(locked):
    made = await make_code(locked)
    store = locked.app.state.dictate_pairings
    now = store.clock()
    store.clock = lambda: now + dr.CODE_TTL_S + 1                                  # the fake clock
    r = await pair(locked, made["code"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "bad_code"
    async with lan(locked.app, basic=PASSWORD) as admin:
        assert (await admin.get(f"/api/dictate/pairings/{made['id']}")).json()["status"] == "expired"


async def test_a_code_lives_ten_minutes(locked):
    made = await make_code(locked)
    store = locked.app.state.dictate_pairings
    now = store.clock()
    store.clock = lambda: now + dr.CODE_TTL_S - 5
    assert (await pair(locked, made["code"])).status_code == 201


@pytest.mark.parametrize("device", [
    None, {}, {"name": "", "client": "mac/0.2.0"}, {"name": "   ", "client": "mac/0.2.0"},
    {"name": "x" * 65, "client": "mac/0.2.0"}, {"name": "\x00\x01\x07", "client": "mac/0.2.0"},
    {"name": 5, "client": "mac/0.2.0"}, {"name": "Mac"}, {"name": "Mac", "client": "MAC/1"},
    {"name": "Mac", "client": "mac"}, {"name": "Mac", "client": "mac/" + "9" * 40}, "Studio Mac"])
async def test_a_bad_device_is_422_and_does_not_burn_the_code(locked, device):
    made = await make_code(locked)
    r = await pair(locked, made["code"], device=device)
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_device"
    assert (await pair(locked, made["code"])).status_code == 201                  # the same code still works


async def test_device_name_control_characters_are_stripped_and_the_key_name_is_capped(locked):
    made = await make_code(locked)
    r = await pair(locked, made["code"], device={"name": "Stu\x00dio\n  Mac\x1b" + "é" * 50, "client": "mac/1.0"})
    assert r.status_code == 201
    row = next(k for k in locked.svc.api_keys.list() if k["paired"])
    assert row["name"].startswith("Whisper Dictate — Studio Mac") and len(row["name"]) <= 64
    assert "\x00" not in row["name"] and "\n" not in row["name"] and "\x1b" not in row["name"]
    assert row["paired"]["device"].startswith("Studio Mac") and len(row["paired"]["device"]) <= 64


async def test_too_many_keys_passes_through_and_keeps_the_code(locked):
    h = locked
    made = await make_code(h)
    while len(h.svc.api_keys.list()) < ak.MAX_KEYS:
        h.svc.api_keys.create("filler", ["v1"])
    r = await pair(h, made["code"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_keys"
    victim = h.svc.api_keys.list()[0]["id"]
    h.svc.api_keys.revoke(victim)
    h.svc.api_keys.purge(victim)
    assert (await pair(h, made["code"])).status_code == 201                       # not spent by the refusal


async def test_pair_rejects_a_bad_body(locked):
    async with lan(locked.app) as c:
        r = await c.post("/v1/dictate/pair", content=b"not json", headers={"content-type": "application/json"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"
        r = await c.post("/v1/dictate/pair", content=b"x" * 9000, headers={"content-type": "application/json"})
        assert r.status_code == 413


async def test_pair_rate_limit_30_per_address_per_minute(locked):
    h = locked
    async with lan(h.app, ip="192.168.1.61") as c:
        for _ in range(30):
            r = await c.post("/v1/dictate/pair", json={"code": "AAAA-BBBB", "device": DEVICE})
            assert r.status_code == 401
        r = await c.post("/v1/dictate/pair", json={"code": "AAAA-BBBB", "device": DEVICE})
        assert r.status_code == 429 and r.headers["retry-after"] == "60" and r.json()["error"]["code"] == "rate_limited"
        made = await make_code(h)
        assert (await c.post("/v1/dictate/pair", json={"code": made["code"], "device": DEVICE})).status_code == 429
    assert (await pair(h, made["code"], ip="192.168.1.62")).status_code == 201     # another address is unaffected


async def test_the_rate_limit_window_slides(locked):
    store = locked.app.state.dictate_pairings
    now = store.clock()
    assert all(store.note_hit("a") for _ in range(30)) and store.note_hit("a") is False
    store.clock = lambda: now + dr.PAIR_WINDOW_S + 1
    assert store.note_hit("a") is True


async def test_the_rate_limit_table_is_bounded(locked, monkeypatch):
    monkeypatch.setattr(dr, "PAIR_GLOBAL_LIMIT", 10**9)           # this one is about the table, not the global cap
    store = locked.app.state.dictate_pairings
    for i in range(dr.PAIR_TRACKED_MAX + 500):
        store.note_hit(f"10.{i // 65536}.{(i // 256) % 256}.{i % 256}")
    assert len(store._hits) <= dr.PAIR_TRACKED_MAX


async def test_the_rate_limit_table_evicts_the_least_recently_used_address(locked, monkeypatch):
    """W5: a scan of fresh addresses pushes out idle ones, never an address that is still being counted."""
    monkeypatch.setattr(dr, "PAIR_GLOBAL_LIMIT", 10**9)
    monkeypatch.setattr(dr, "PAIR_TRACKED_MAX", 50)
    store = locked.app.state.dictate_pairings
    store.note_hit("idle")
    store.note_hit("busy")
    for i in range(200):
        store.note_hit(f"10.0.0.{i}")
        store.note_hit("busy")                                    # touched all along: stays
    assert "busy" in store._hits and "idle" not in store._hits and len(store._hits) == 50


async def test_a_global_cap_on_code_attempts_across_all_addresses(locked, monkeypatch):
    store = locked.app.state.dictate_pairings
    now = store.clock()
    assert all(store.note_hit(f"10.1.{i // 256}.{i % 256}") for i in range(dr.PAIR_GLOBAL_LIMIT))
    assert store.note_hit("192.168.1.99") is False               # a fresh address is refused too
    store.clock = lambda: now + dr.PAIR_WINDOW_S + 1
    assert store.note_hit("192.168.1.99") is True


async def test_the_global_cap_answers_429_over_http(locked, monkeypatch):
    monkeypatch.setattr(dr, "PAIR_GLOBAL_LIMIT", 3)
    codes = []
    for i in range(4):
        async with lan(locked.app, ip=f"192.168.1.{70 + i}") as c:
            codes.append((await c.post("/v1/dictate/pair", json={"code": "AAAA-BBBB", "device": DEVICE})).status_code)
    assert codes == [401, 401, 401, 429]


async def test_cancel_of_a_claimed_pairing_changes_nothing_and_the_key_is_issued(locked):
    """W3: a device holds the code (the key is being made): cancel returns the in-progress view, not "cancelled"."""
    h = locked
    made = await make_code(h)
    store = h.app.state.dictate_pairings
    p = store.claim(made["code"])                                   # the device side has the code...
    async with lan(h.app, basic=PASSWORD) as admin:
        r = await admin.delete(f"/api/dictate/pairings/{made['id']}")
        assert r.status_code == 200 and r.json()["status"] == "waiting" and r.json()["device"] is None
        assert p.cancelled is False
        store.done(p, "Studio Mac", "01KEYID")                      # ...and its key arrives
        r = await admin.delete(f"/api/dictate/pairings/{made['id']}")
        assert r.json()["status"] == "paired" and r.json()["device"] == {"name": "Studio Mac", "key_id": "01KEYID"}
    # a released claim (refused key) can still be cancelled afterwards
    again = await make_code(h)
    q = store.claim(again["code"])
    store.release(q)
    async with lan(h.app, basic=PASSWORD) as admin:
        assert (await admin.delete(f"/api/dictate/pairings/{again['id']}")).json()["status"] == "cancelled"


async def test_bad_codes_never_lock_the_console_and_bad_keys_still_do(locked):
    h = locked
    guard = h.svc.auth
    ip = "192.168.1.63"
    async with lan(h.app, ip=ip) as c:
        for _ in range(guard.max_failures + 5):                    # more bad codes than the lockout allows
            await c.post("/v1/dictate/pair", json={"code": "AAAA-BBBB", "device": DEVICE})
    assert guard.locked(ip) is False
    async with lan(h.app, ip=ip, basic=PASSWORD) as c:
        assert (await c.get("/api/health")).status_code == 200      # the console is still open to that address
    bad = "192.168.1.64"
    async with lan(h.app, ip=bad, key="wak_aaaaaaaa_" + "A" * 43) as c:
        for _ in range(guard.max_failures):
            assert (await c.get("/v1/dictate/state")).status_code == 401
        assert (await c.get("/v1/dictate/state")).status_code == 429       # bad credentials keep their own lockout


# ------------------------------------------------------------------ the gate's exact exemption
async def test_only_the_exact_pair_paths_are_exempt(locked):
    async with lan(locked.app) as c:
        # the route answers (its own errors, not the gate's)
        for p in ("/v1/dictate/pair", "/openai/v1/dictate/pair"):
            r = await c.post(p, json={})
            assert r.status_code == 422 and r.json()["error"]["code"] == "bad_device", p
        # neighbours stay behind the gate
        for method, path in (("POST", "/v1/dictate/pairx"), ("POST", "/V1/dictate/pair"), ("POST", "/v1/dictate/pair/"),
                             ("POST", "/openai/v1/dictate/pair/x"), ("GET", "/v1/dictate/pair"),
                             ("PUT", "/v1/dictate/pair"), ("DELETE", "/v1/dictate/pair"),
                             ("GET", "/v1/dictate/state"), ("POST", "/api/dictate/pair")):
            r = await c.request(method, path, json={})
            assert r.status_code == 401, (method, path, r.status_code)
            assert "bad_device" not in r.text and "bad_code" not in r.text


def test_exempt_table():
    ex = AccessAuthMiddleware._exempt
    assert ex("POST", "/v1/dictate/pair") and ex("POST", "/openai/v1/dictate/pair") and ex("POST", "/api/worker/pair")
    for method, path in (("GET", "/v1/dictate/pair"), ("DELETE", "/v1/dictate/pair"), ("POST", "/v1/dictate/pairx"),
                         ("POST", "/V1/dictate/pair"), ("POST", "/v1/dictate/pair/"), ("POST", "/v1/dictate"),
                         ("POST", "/openai/v1/dictate/pairx"), ("POST", "//v1/dictate/pair")):
        assert not ex(method, path), (method, path)


# ------------------------------------------------------------------ DELETE /v1/dictate/pair (self-unpair)
async def test_unpair_revokes_the_calling_key_only(locked):
    h = locked
    other_id = h.svc.api_keys.create("another", ["v1"])[0]["id"]
    made = await make_code(h)
    body = (await pair(h, made["code"])).json()
    events = record_topics(h)
    async with lan(h.app, key=body["key"]) as c:
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 204 and r.headers["cache-control"] == "no-store" and r.content == b""
        assert (await c.get("/v1/dictate/state")).status_code == 401           # revoked at once
        assert (await c.delete("/v1/dictate/pair")).status_code == 401         # and it can't unpair twice
    assert "api_keys" in events
    rows = {k["id"]: k for k in h.svc.api_keys.list()}
    assert rows[body["key_id"]]["revoked_at"] and rows[other_id]["revoked_at"] is None


async def test_unpair_without_a_key_is_409_not_a_key(locked):
    h = locked
    async with lan(h.app, basic=PASSWORD) as c:                                 # the console password
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_a_key"
    async with lan(h.app) as c:                                                 # nobody: the gate
        assert (await c.delete("/v1/dictate/pair")).status_code == 401
    h.svc.auth.clear_password()
    async with lan(h.app) as c:                                                 # an open server
        assert (await c.delete("/v1/dictate/pair")).status_code == 409
    async with loop(h.app) as c:                                                # loopback
        assert (await c.delete("/v1/dictate/pair")).status_code == 409


async def test_unpair_of_a_dead_key_on_an_open_server_is_410(locked):
    h = locked
    body = (await pair(h, (await make_code(h))["code"])).json()
    h.svc.api_keys.revoke(body["key_id"])
    h.svc.auth.clear_password()
    async with lan(h.app, key=body["key"]) as c:                                # revoked, server open
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 410 and r.json()["error"]["code"] == "already_revoked"
    async with lan(h.app, key="wak_abcdefgh_" + "A" * 43) as c:                 # never existed
        assert (await c.delete("/v1/dictate/pair")).status_code == 410
    async with lan(h.app, key="not-a-wak") as c:                                # not wak_-shaped
        assert (await c.delete("/v1/dictate/pair")).status_code == 409


async def test_unpair_with_loopback_trust_never_410s_a_live_key(settings, make_harness):
    settings.auth_trust_loopback = True
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    row, secret = h.svc.api_keys.create("mac", ["v1"])
    async with loop(h.app) as c:
        c.headers["authorization"] = f"Bearer {secret}"
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 204                                             # live: unpaired normally
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 410                                             # now dead
    assert h.svc.api_keys.get(row["id"])["revoked_at"]


async def test_unpair_of_a_legacy_key_is_409(settings, make_harness):
    settings.api_key = "legacy-env-key-123456"
    settings.auth_trust_loopback = False
    h = await make_harness()
    async with lan(h.app, key="legacy-env-key-123456") as c:
        assert (await c.get("/v1/dictate/state")).json()["auth"]["via"] == "key"
        r = await c.delete("/v1/dictate/pair")
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_a_key"
        assert (await c.get("/v1/dictate/state")).status_code == 200            # still valid


# ------------------------------------------------------------------ keys and the console
async def test_with_a_password_a_key_reads_state_but_not_the_console(locked):
    h = locked
    _, key = h.svc.api_keys.create("studio", ["v1"])
    async with lan(h.app, key=key) as c:
        assert (await c.get("/v1/dictate/state")).status_code == 200
        for path in ("/api/health", "/api/keys", "/api/vocabulary", "/api/textmodel", "/api/gpu-share",
                     "/api/dictation/assistant", "/api/tls"):
            assert (await c.get(path)).status_code == 401, path


async def test_require_a_key_with_no_password(settings, make_harness):
    settings.auth_trust_loopback = True
    h = await make_harness()
    h.svc.api_keys.set_required("v1", True)
    _, key = h.svc.api_keys.create("studio", ["v1"])
    async with lan(h.app) as c:
        assert (await c.get("/v1/dictate/state")).status_code == 401
        assert (await c.get("/api/health")).status_code == 200               # /api is not what the switch gates
    async with lan(h.app, key=key) as c:
        r = await c.get("/v1/dictate/state")
        assert r.status_code == 200 and r.json()["auth"]["via"] == "key"


async def test_an_older_app_answers_404_for_the_state_route(h):
    # the fallback contract: a route that does not exist is a plain 404 (clients then use the /api reads)
    assert (await h.client.get("/v1/dictate/nonexistent")).status_code in (404, 405)


# ------------------------------------------------------------------ nothing secret in the logs
async def test_neither_the_code_nor_the_key_is_logged(locked, caplog):
    caplog.set_level(logging.DEBUG)
    h = locked
    made = await make_code(h)
    await pair(h, "ZZZZ-9999")                                    # a wrong code
    r = await pair(h, made["code"])
    await pair(h, made["code"])                                   # a used code
    key = r.json()["key"]
    async with lan(h.app, key=key) as c:
        await c.get("/v1/dictate/state")
        await c.delete("/v1/dictate/pair")
    async with lan(h.app, key=key) as c:
        await c.get("/v1/dictate/state")                          # a revoked key, refused
    text = caplog.text
    assert made["code"] not in text and "ZZZZ-9999" not in text
    assert key not in text and key.split("_", 2)[2] not in text and hash_of(key) not in text
    assert any("dictate pairing" in rec.getMessage() for rec in caplog.records)    # but ids are logged


# ------------------------------------------------------------------ GET /api/tls
def make_cert(tmp_path, san="DNS:gpu-laptop.local,IP:192.168.1.50") -> Path:
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "30",
                    "-subj", "/CN=whisper-asr-local", "-addext", f"subjectAltName={san}",
                    "-keyout", str(key), "-out", str(crt)], check=True, capture_output=True)
    return crt


def put_public(settings, crt: Path) -> str:
    pub = Path(settings.tls_public_dir)
    pub.mkdir(parents=True, exist_ok=True)
    (pub / "server.crt").write_text(crt.read_text())
    der = tls_info._cert_der(str(crt))
    spki = tls_info.spki_sha256_b64(der)
    (pub / "spki_sha256").write_text(spki + "\n")
    return spki


async def test_api_tls_is_null_without_make_tls(h):
    r = await h.client.get("/api/tls")
    assert r.status_code == 200 and r.json() == {"tls": None} and r.headers["cache-control"] == "no-store"


async def test_api_tls_reports_the_certificate(settings, make_harness, tmp_path, monkeypatch):
    spki = put_public(settings, make_cert(tmp_path))
    settings.app_tls_port = 9443
    h = await make_harness()
    async with lan(h.app, ip="192.168.1.50") as c:
        info = (await c.get("/api/tls")).json()["tls"]
    assert set(info) == {"url", "spki_sha256", "short", "names", "not_after"}
    assert info["url"] == "https://192.168.1.50:9443" and info["spki_sha256"] == spki
    assert re.fullmatch(r"([0-9A-F]{4} ){7}[0-9A-F]{4}", info["short"])
    assert info["short"].replace(" ", "") == base64.b64decode(spki).hex().upper()[:32]
    assert info["names"] == ["gpu-laptop.local", "192.168.1.50"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", info["not_after"])
    # a DNS name in the Host header, behind the proxy's forwarded host: the hostname only, the TLS port
    async with lan(h.app, ip="192.168.1.50", headers={"host": "gpu-laptop.local:9000"}) as c:
        assert (await c.get("/api/tls")).json()["tls"]["url"] == "https://gpu-laptop.local:9443"


async def test_api_tls_survives_a_damaged_hash_file_and_an_unreadable_certificate(settings, make_harness, tmp_path):
    spki = put_public(settings, make_cert(tmp_path))
    pub = Path(settings.tls_public_dir)
    (pub / "spki_sha256").write_text("not base64 at all\n")
    h = await make_harness()
    assert (await h.client.get("/api/tls")).json()["tls"]["spki_sha256"] == spki        # recomputed from the certificate
    (pub / "server.crt").write_text("garbage")
    assert (await h.client.get("/api/tls")).json() == {"tls": None}                       # nothing to rely on
    (pub / "spki_sha256").write_text(spki + "\n")
    info = (await h.client.get("/api/tls")).json()["tls"]
    assert info["spki_sha256"] == spki and info["names"] == [] and info["not_after"] is None


# ------------------------------------------------------------------ shared vectors
def test_spki_vectors_match_the_servers_own_computation():
    doc = json.loads(shared("tls_pins.json").read_text())
    assert doc["_doc"] and {v["key_type"] for v in doc["vectors"]} == {"rsa2048", "ec-p256"}
    assert {v["x509_version"] for v in doc["vectors"]} == {1, 3}
    for v in doc["vectors"]:
        der = base64.b64decode(v["cert_der_b64"])
        assert tls_info.spki_sha256_b64(der) == v["spki_sha256_b64"], v["name"]
        assert tls_info.short(v["spki_sha256_b64"]) == v["short"], v["name"]
    # a v1 certificate really has no [0] version element (that is what the vector is for), a v3 one has it
    for v in doc["vectors"]:
        der = base64.b64decode(v["cert_der_b64"])
        _, tbs_start, _ = tls_info._tlv(der, 0)
        _, first_child, _ = tls_info._tlv(der, tbs_start)
        assert (der[first_child] == 0xA0) is (v["x509_version"] == 3), v["name"]


def test_malformed_certificates_are_refused_not_crashed_on():
    for v in json.loads(shared("tls_pins.json").read_text())["malformed"]:
        with pytest.raises(ValueError):
            tls_info.spki_sha256_b64(base64.b64decode(v["cert_der_b64"]))


def classify(url: str) -> str:
    """The reference classifier for dictate/testdata/server_url_policy.json (plan 2.4); the Swift and Linux clients
    must give the same answers. It lives here only to prove the vectors are self-consistent."""
    from urllib.parse import urlsplit
    import ipaddress
    if not isinstance(url, str) or url != url.strip() or " " in url:
        return "refuse"
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return "refuse"
    scheme = u.scheme.lower()
    host = (u.hostname or "").lower()
    if scheme not in ("http", "https") or not host or u.username is not None or u.password is not None:
        return "refuse"
    if port is not None and not 1 <= port <= 65535:
        return "refuse"
    if scheme == "https":
        return "allow"
    if host in ("localhost", "127.0.0.1", "::1"):
        return "allow"
    try:
        ipaddress.ip_address(host)
        return "warn"
    except ValueError:
        pass
    if host.endswith(".local") and len(host) > len(".local"):
        return "warn"
    return "warn" if "." not in host else "refuse"


def test_server_url_policy_vectors_are_consistent():
    doc = json.loads(shared("server_url_policy.json").read_text())
    assert doc["_doc"] and len(doc["cases"]) >= 30
    assert {c["expect"] for c in doc["cases"]} == {"allow", "warn", "refuse"}
    for c in doc["cases"]:
        assert classify(c["url"]) == c["expect"], c


# ------------------------------------------------------------------ the event feed names the keys topic
async def test_events_topic_for_keys():
    from whisper_app.events import TABLE_TOPIC
    assert TABLE_TOPIC["api_keys"] == "api_keys"


def record_topics(h) -> list:
    from whisper_app.events import TABLE_TOPIC
    seen: list = []
    previous = h.svc.db.on_write

    def hook(table, key):
        if TABLE_TOPIC.get(table):
            seen.append(TABLE_TOPIC[table])
        if previous:
            previous(table, key)
    h.svc.db.on_write = hook
    return seen


def test_tls_info_decodes_names_and_expiry_from_a_real_certificate(settings, tmp_path):
    """Guards the private `ssl._ssl._test_decode_cert` the decoder leans on: a Python upgrade that drops it fails here."""
    crt = make_cert(tmp_path, san="DNS:gpu-laptop.local,DNS:nas.lan,IP:192.168.1.50")
    info = tls_info._decode(str(crt))
    assert [v for k, v in info["subjectAltName"] if k == "DNS"] == ["gpu-laptop.local", "nas.lan"]
    assert ("IP Address", "192.168.1.50") in info["subjectAltName"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", tls_info._not_after(info["notAfter"]))
    put_public(settings, crt)
    got = tls_info.read(settings.tls_public_dir, "gpu-laptop.local", 8443)
    assert got["names"] == ["gpu-laptop.local", "nas.lan", "192.168.1.50"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", got["not_after"])


# ------------------------------------------------------------------ compose: the TLS private key stays out of the app
def compose_file() -> Path:
    here = Path(__file__).resolve()
    for root in (here.parents[1], here.parents[2]):
        if (root / "docker-compose.yml").exists():
            return root / "docker-compose.yml"
    pytest.skip("docker-compose.yml is not in this image")


def mounts(service: dict) -> list[dict]:
    """Every volume of a compose service as {type, source, target}, short or long syntax."""
    out = []
    for v in service.get("volumes", []):
        if isinstance(v, str):
            parts = v.split(":")
            src, target = (parts[0], parts[1]) if len(parts) > 1 else (None, parts[0])
            out.append({"type": "bind" if src and ("/" in src or src.startswith(".")) else "volume",
                        "source": src, "target": target})
        else:
            out.append({"type": v.get("type"), "source": v.get("source"), "target": v["target"], "read_only": v.get("read_only")})
    return out


def exposes_tls_dir(source: str | None) -> bool:
    """Does a bind source (relative to the compose file) contain run/tls (so server.key)? ./run and above do."""
    if not source or source.startswith(("$", "/", "~")):
        return False                                        # ${HOME}/... and absolute paths are somewhere else
    s = posixpath.normpath(source)
    return s in (".", "..", "run") or (s.startswith("run/tls") and s != "run/tls/public" and not s.startswith("run/tls/public/"))


@pytest.mark.parametrize("name", ["app", "app-dev"])
def test_no_app_mount_exposes_the_tls_private_key(name):
    services = yaml.safe_load(compose_file().read_text())["services"]
    ms = mounts(services[name])
    for m in ms:
        if m["type"] == "bind" and exposes_tls_dir(m["source"]):
            # allowed only when the target's tls/ is masked by an empty read-only tmpfs
            under = posixpath.join(m["target"], posixpath.relpath("run/tls", posixpath.normpath(m["source"])))
            masks = [x for x in ms if x["type"] == "tmpfs" and posixpath.normpath(x["target"]) == posixpath.normpath(under)]
            assert masks and masks[0]["read_only"] is True, f"{name}: {m['source']} -> {m['target']} exposes run/tls"
    tls_binds = [m for m in ms if m["type"] == "bind" and "tls" in (m["source"] or "")]
    assert all(m["target"] == "/tls-public" and posixpath.normpath(m["source"]) == "run/tls/public" for m in tls_binds)
    if name == "app":
        assert [m["target"] for m in tls_binds] == ["/tls-public"]
        assert any(m["type"] == "tmpfs" and m["target"] == "/host-run/tls" for m in ms)


def test_the_exposure_check_itself_catches_the_mistakes():
    assert exposes_tls_dir("./run") and exposes_tls_dir(".") and exposes_tls_dir("./run/tls") and exposes_tls_dir("run/tls/server.key")
    assert not exposes_tls_dir("./run/tls/public") and not exposes_tls_dir("./run/helper/requests") and not exposes_tls_dir("${HOME}/Documents")



@pytest.mark.parametrize("sep", ["-", "\u2013", "\u2014", "\u2212", "\u2010", " ", ""])
def test_a_code_typed_with_a_smart_dash_or_no_dash_is_accepted(locked, sep):
    """BUG-MAC-1: a macOS smart dash turns the code's "-" into an en dash; the server maps any dash back."""
    store = locked.app.state.dictate_pairings
    p = store.create(None)
    head, tail = p.code.split("-")
    assert store.claim(f" {head.lower()}{sep}{tail} ") is p


def test_a_code_with_other_characters_is_still_refused(locked):
    store = locked.app.state.dictate_pairings
    p = store.create(None)
    head, tail = p.code.split("-")
    with pytest.raises(dr.PairError) as e:
        store.claim(f"{head}x{tail}")
    assert e.value.status == 401


@pytest.mark.parametrize("route", ["/v1/dictate/state", "/openai/v1/dictate/state", "/v1/models/x", "/v1/audio/transcriptions"])
async def test_an_open_server_refuses_a_dead_key_and_still_serves_no_key_and_a_live_key(locked, route):
    """A revoked/unknown `wak_` key is 401 key_revoked (not anonymous) on an open server, from the LAN and loopback."""
    h = locked
    live_row, live = h.svc.api_keys.create("live", ["v1"])
    body = (await pair(h, (await make_code(h))["code"])).json()
    h.svc.api_keys.revoke(body["key_id"])
    h.svc.auth.clear_password()
    for client in (lan(h.app, key=body["key"]), lan(h.app, key="wak_abcdefgh_" + "A" * 43), loop(h.app)):
        async with client as c:
            if client is not None and "authorization" not in c.headers:
                c.headers["authorization"] = f"Bearer {body['key']}"          # loopback with the dead key
            r = await c.get(route)
            assert r.status_code == 401, route
            assert "pair again" in r.text and "key_revoked" in r.text
    if route.endswith("/dictate/state"):
        async with lan(h.app) as c:
            assert (await c.get(route)).status_code == 200                     # no key: open server
        async with lan(h.app, key=live) as c:
            assert (await c.get(route)).status_code == 200                     # live key


async def test_a_dead_key_from_trusted_loopback_is_refused_too(settings, make_harness):
    settings.auth_trust_loopback = True
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    row, secret = h.svc.api_keys.create("mac", ["v1"])
    h.svc.api_keys.revoke(row["id"])
    async with loop(h.app) as c:
        assert (await c.get("/v1/dictate/state")).status_code == 200              # no key: trusted
        c.headers["authorization"] = f"Bearer {secret}"
        r = await c.get("/v1/dictate/state")
        assert r.status_code == 401 and r.json()["error"]["code"] == "key_revoked"
