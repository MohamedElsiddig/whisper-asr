"""Optional access password (2026-10-23): guard, seeding, and the ASGI gate on non-loopback requests.

The integration tests set AUTH_TRUST_LOOPBACK=0 and use an ASGI client whose address is not loopback, so
the loopback exemption can never make them pass silently.
"""
import base64
import json
import logging
import threading

import httpx
import pytest

from whisper_app.auth import AccessGuard, basic_secret
from whisper_app.config import Settings
from whisper_app.db import Database

PASSWORD = "let-me-in-42"


def _lan(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.50", 40000)),
                             base_url="http://192.168.1.50:9000")


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


@pytest.fixture
async def gate(settings, make_harness):
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    async with _lan(h.app) as client:
        yield h, client


# ---------------- guard (no HTTP) ----------------
def _guard(tmp_path):
    db = Database(str(tmp_path / "unit.db"))
    return AccessGuard(db, iterations=1000), db


def test_guard_set_verify_clear(tmp_path):
    guard, db = _guard(tmp_path)
    assert guard.password_set is False and guard.verify("anything") is False
    guard.set_password("correct horse")
    assert guard.password_set is True
    assert guard.verify("correct horse") is True
    assert guard.verify("correct hors") is False
    raw = db.one("SELECT value FROM settings WHERE key='access_password'")["value"]
    assert "correct horse" not in raw                      # never plaintext at rest
    record = json.loads(raw)
    assert record["scheme"] == "pbkdf2_sha256" and record["iterations"] == 1000
    assert len(bytes.fromhex(record["salt"])) == 16 and record["hash"]
    guard.clear_password()
    assert guard.password_set is False and guard.verify("correct horse") is False
    assert db.get_setting("access_password") == ""


def test_guard_empty_is_off_but_distinct_from_absent(tmp_path):
    guard, db = _guard(tmp_path)
    assert db.has_setting("access_password") is False and guard.password_set is False
    db.set_setting("access_password", "")
    guard.reload()
    assert db.has_setting("access_password") is True and guard.password_set is False


def test_guard_cache_avoids_rehashing(tmp_path):
    guard, _ = _guard(tmp_path)
    guard.set_password("cache-me-now")
    assert guard.verify("cache-me-now") is True
    assert guard.verify("cache-me-now") is True
    assert guard.pbkdf2_calls == 1                      # second hit came from the cache
    guard.set_password("cache-me-now")                  # a new salt invalidates the cache
    assert guard.password_set and guard.verify("cache-me-now") is True
    assert guard.pbkdf2_calls == 2


def test_guard_malformed_record_refuses(tmp_path):
    guard, db = _guard(tmp_path)
    db.set_setting("access_password", {"scheme": "pbkdf2_sha256", "salt": "zz", "iterations": 0, "hash": "zz"})
    guard.reload()
    assert guard.password_set is True and guard.verify("whatever") is False


def test_external_clear_is_picked_up(tmp_path):
    """`make reset-password` writes from another process; the running guard must notice without a restart."""
    guard, _ = _guard(tmp_path)
    other = Database(str(tmp_path / "unit.db"))
    guard.set_password("external-clear")
    guard.record_ttl = 0
    other.set_setting("access_password", "")
    assert guard.password_set is False and guard.verify("external-clear") is False
    other.close()


def test_basic_secret_username_tolerance_and_latin1():
    assert basic_secret(base64.b64encode(b"user:secret").decode()) == "secret"
    assert basic_secret(base64.b64encode(b"secret:").decode()) == "secret"     # username-only client
    assert basic_secret(base64.b64encode(b"just-a-secret").decode()) == "just-a-secret"
    assert basic_secret("not base64!!") is None
    # latin-1 fallback when the bytes are not valid UTF-8
    assert basic_secret(base64.b64encode(b"p\xe4ssword-1:").decode()) == "pässword-1"


def test_env_names_are_wired(monkeypatch, clean_env):
    monkeypatch.setenv("AUTH_TRUST_LOOPBACK", "0")
    monkeypatch.setenv("APP_PASSWORD", "env-seed-123")
    monkeypatch.setenv("AUTH_PBKDF2_ITERATIONS", "1200")
    monkeypatch.setenv("AUTH_MAX_FAILURES", "3")
    s = Settings()
    assert s.auth_trust_loopback is False
    assert s.app_password == "env-seed-123"
    assert s.auth_pbkdf2_iterations == 1200 and s.auth_max_failures == 3


# ---------------- the gate ----------------
async def test_gate_rejects_everything_without_credentials(gate):
    h, client = gate
    for path in ("/api/settings", "/api/jobs", "/api/events", "/mcp", "/", "/docs"):
        r = await client.get(path)
        assert r.status_code == 401, path
        assert r.headers["www-authenticate"].startswith('Basic realm="Whisper ASR"')
    assert (await client.get("/api/jobs")).json()["error"] == "authentication required"
    oai = await client.post("/v1/audio/transcriptions")
    assert oai.status_code == 401
    assert oai.json()["error"]["type"] == "authentication_error"
    # AUTH_TRUST_LOOPBACK=0: the loopback exemption is off, so even 127.0.0.1 is gated.
    assert (await h.client.get("/api/settings")).status_code == 401


async def test_models_is_public_on_v1_only(gate):
    _, client = gate
    assert (await client.get("/v1/models")).status_code == 200
    assert (await client.get("/openai/v1/models")).status_code == 401
    # the exemption is a case-sensitive path match, not a prefix: anything else is gated
    assert (await client.get("/V1/models")).status_code == 401
    assert (await client.get("/v1/models/")).status_code == 401
    assert (await client.get("/v1/models-extra")).status_code == 401


async def test_models_head_is_public_and_head_errors_have_no_body(gate):
    _, client = gate
    # HEAD is exempt from the gate like GET; the route itself only answers GET, so 405 (never 401).
    head = await client.head("/v1/models")
    assert head.status_code == 405 and "www-authenticate" not in head.headers
    denied = await client.head("/api/jobs")
    assert denied.status_code == 401
    assert denied.content == b""                                  # never a body on HEAD
    assert denied.headers["www-authenticate"].startswith('Basic realm="Whisper ASR"')


async def test_options_is_exempt(gate):
    _, client = gate
    for path in ("/api/settings", "/v1/audio/transcriptions", "/mcp"):
        r = await client.options(path, headers={"origin": "http://192.168.1.50:9000",
                                                "access-control-request-method": "POST"})
        assert r.status_code not in (401, 429), path


@pytest.mark.parametrize("headers", [
    {"x-forwarded-for": "127.0.0.1"},
    {"x-forwarded-for": "127.0.0.1, 10.0.0.1"},
    {"forwarded": "for=127.0.0.1"},
    {"host": "localhost:9000"},
    {"x-real-ip": "127.0.0.1"},
    {"x-client-ip": "127.0.0.1"},
])
async def test_spoofed_identity_headers_do_not_bypass(gate, headers):
    """Only the ASGI client address counts: proxies and the Host header are client-controlled."""
    _, client = gate
    assert (await client.get("/api/jobs", headers=headers)).status_code == 401
    ok = {**headers, "authorization": f"Bearer {PASSWORD}"}
    assert (await client.get("/api/jobs", headers=ok)).status_code == 200


async def test_verify_runs_off_the_event_loop(gate, monkeypatch):
    """PBKDF2 must not run on the loop thread, or one login stalls SSE, audio streaming and the queue."""
    h, client = gate
    threads: list[str] = []
    real = h.svc.auth.verify

    def spy(secret):
        threads.append(threading.current_thread().name)
        return real(secret)

    monkeypatch.setattr(h.svc.auth, "verify", spy)
    r = await client.get("/api/jobs", headers={"authorization": f"Bearer {PASSWORD}"})
    assert r.status_code == 200
    assert threads and threads[0] != threading.current_thread().name


async def test_basic_bearer_and_username_tolerance(gate):
    _, client = gate
    assert (await client.get("/api/settings", headers={"authorization": _basic("someone", PASSWORD)})).status_code == 200
    assert (await client.get("/api/settings", headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 200
    assert (await client.get("/api/settings", headers={"authorization": _basic(PASSWORD, "")})).status_code == 200
    assert (await client.get("/api/settings", headers={"authorization": _basic("x", "wrong-password")})).status_code == 401


async def test_transcription_401_then_200(gate, wav):
    _, client = gate
    with open(wav, "rb") as f:
        assert (await client.post("/v1/audio/transcriptions",
                                  files={"file": ("a.wav", f, "audio/wav")})).status_code == 401
    for header in (_basic("user", PASSWORD), f"Bearer {PASSWORD}"):
        with open(wav, "rb") as f:
            r = await client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                  headers={"authorization": header})
        assert r.status_code == 200 and r.json() == {"text": "مرحبا access to GoDaddy"}


async def test_health_lan_401_loopback_200(settings, make_harness):
    # default AUTH_TRUST_LOOPBACK (True): the container healthcheck keeps working, the LAN does not.
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    async with _lan(h.app) as client:
        assert (await client.get("/api/health")).status_code == 401
        assert (await client.get("/v1/models")).status_code == 200
    assert (await h.client.get("/api/health")).status_code == 200


async def test_lockout_after_ten_failures(gate):
    _, client = gate
    bad = {"authorization": f"Bearer {'nope' * 5}"}
    for _ in range(10):
        assert (await client.get("/api/settings", headers=bad)).status_code == 401
    r = await client.get("/api/settings", headers=bad)
    assert r.status_code == 429 and r.headers["retry-after"] == "30"
    assert r.json()["error"] == "too many failed attempts"
    # locked out even with the right password
    assert (await client.get("/api/settings", headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 429
    # and the OpenAI shape follows the path
    assert (await client.post("/v1/audio/transcriptions", headers=bad)).json()["error"]["type"] == "authentication_error"


async def test_success_resets_failures(gate):
    _, client = gate
    bad = {"authorization": f"Bearer {'nope' * 5}"}
    for _ in range(9):
        assert (await client.get("/api/settings", headers=bad)).status_code == 401
    assert (await client.get("/api/settings", headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 200
    assert (await client.get("/api/settings", headers=bad)).status_code == 401   # counter restarted
    assert (await client.get("/api/settings", headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 200


async def test_set_and_clear_through_the_api(gate):
    _, client = gate
    auth = {"authorization": f"Bearer {PASSWORD}"}
    body = (await client.get("/api/settings", headers=auth)).json()
    assert body["access_password_set"] is True and "hash" not in body
    assert PASSWORD not in json.dumps(body)

    r = await client.put("/api/settings", json={"access_password_clear": True}, headers=auth)
    assert r.status_code == 200 and r.json()["access_password_set"] is False
    assert (await client.get("/api/jobs")).status_code == 200          # open again, no credentials

    r = await client.put("/api/settings", json={"access_password": "new-secret-99"})
    assert r.status_code == 200 and r.json()["access_password_set"] is True
    assert "new-secret-99" not in r.text
    assert (await client.get("/api/jobs")).status_code == 401
    assert (await client.get("/api/jobs", headers={"authorization": "Bearer new-secret-99"})).status_code == 200


@pytest.mark.parametrize("body", [
    {"access_password": "short"},                                   # too short
    {"access_password": " " * 12},                                  # whitespace only
    {"access_password": " padded-pass "},                           # leading/trailing whitespace
    {"access_password": None},                                      # explicit null
    {"access_password": 12345678},                                  # not a string
    {"access_password": "x" * 201},                                 # too long
    {"access_password": "good-password", "access_password_clear": True},   # both fields
    {"access_password_clear": None},                                # explicit null
    {"access_password_clear": "yes"},                               # not a bool
])
async def test_password_validation_never_echoes(gate, body):
    _, client = gate
    r = await client.put("/api/settings", json=body, headers={"authorization": f"Bearer {PASSWORD}"})
    assert r.status_code == 422
    assert "good-password" not in r.text and "padded-pass" not in r.text
    # the password still works: a rejected change never touches the stored one
    assert (await client.get("/api/settings", headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 200


async def test_env_seed_and_loopback(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    settings.app_password = "seed-pass-123"
    h = await make_harness()
    assert h.svc.auth.password_set is True
    assert (await h.client.get("/api/jobs")).status_code == 200          # loopback (healthcheck, stdio MCP)
    async with _lan(h.app) as client:
        assert (await client.get("/api/jobs")).status_code == 401
        ok = await client.get("/api/jobs", headers={"authorization": "Bearer seed-pass-123"})
        assert ok.status_code == 200


async def test_explicit_off_wins_over_env_seed(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    settings.app_password = "seed-pass-123"
    first = await make_harness()
    assert first.svc.auth.password_set is True
    first.svc.auth.clear_password()
    second = await make_harness(settings_override=settings)
    assert second.svc.auth.password_set is False                       # "" beats APP_PASSWORD on later boots


async def test_invalid_env_seed_warns_and_starts_open(settings, make_harness, caplog):
    """A bad APP_PASSWORD must not crash-loop the container: warn (never the value) and start with no password."""
    settings.auth_pbkdf2_iterations = 1000
    settings.app_password = "sekrit"                                    # too short
    with caplog.at_level(logging.WARNING, logger="whisper_app.services"):
        h = await make_harness()
    assert h.svc.auth.password_set is False
    assert (await h.client.get("/api/jobs")).status_code == 200        # open, not bricked
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("APP_PASSWORD ignored" in m for m in warnings)
    assert not any("sekrit" in m for m in warnings)                    # the value is never logged


async def test_whitespace_env_seed_is_ignored(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    settings.app_password = "   "
    h = await make_harness()
    assert h.svc.auth.password_set is False
    assert (await h.client.get("/api/jobs")).status_code == 200


async def test_startup_warns_when_published_beyond_loopback(settings, make_harness, monkeypatch, caplog):
    monkeypatch.setenv("APP_BIND", "0.0.0.0")
    settings.auth_pbkdf2_iterations = 1000
    with caplog.at_level(logging.WARNING, logger="whisper_app.main"):
        await make_harness()
    assert any("AUTH_TRUST_LOOPBACK" in r.getMessage() for r in caplog.records)


async def test_no_startup_warning_on_loopback_bind(settings, make_harness, monkeypatch, caplog):
    monkeypatch.setenv("APP_BIND", "127.0.0.1")
    settings.auth_pbkdf2_iterations = 1000
    with caplog.at_level(logging.WARNING, logger="whisper_app.main"):
        await make_harness()
    assert not any("AUTH_TRUST_LOOPBACK" in r.getMessage() for r in caplog.records)


async def test_legacy_api_key_still_accepted_on_openai_paths(settings, make_harness, wav):
    settings.auth_pbkdf2_iterations = 1000
    settings.auth_trust_loopback = False
    settings.api_key = "legacy-key-123"
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    async with _lan(h.app) as client:
        with open(wav, "rb") as f:
            r = await client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                  headers={"authorization": "Bearer legacy-key-123"})
        assert r.status_code == 200
        assert (await client.get("/api/jobs", headers={"authorization": "Bearer legacy-key-123"})).status_code == 401
        with open(wav, "rb") as f:
            r = await client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                  headers={"authorization": f"Bearer {PASSWORD}"})
        assert r.status_code == 200
        with open(wav, "rb") as f:
            r = await client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                  headers={"authorization": "Bearer wrong"})
        assert r.status_code == 401


# ---------------- item 6: the pairing exemption is exact; bad pairing codes are not bad credentials
def test_exempt_paths_are_exact():
    ex = __import__("whisper_app.auth", fromlist=["AccessAuthMiddleware"]).AccessAuthMiddleware._exempt
    for method, path in (("POST", "/v1/dictate/pair"), ("POST", "/openai/v1/dictate/pair"), ("POST", "/api/worker/pair"),
                         ("GET", "/v1/models"), ("GET", "/api/worker/install.sh")):
        assert ex(method, path), (method, path)
    for method, path in (("POST", "/v1/dictate/pairx"), ("POST", "/V1/dictate/pair"), ("POST", "/v1/dictate/pair/"),
                         ("GET", "/v1/dictate/pair"), ("DELETE", "/v1/dictate/pair"), ("POST", "/v1/dictate/state"),
                         ("POST", "/api/dictate/pairings"), ("POST", "/openai/v1/dictate/pair/x")):
        assert not ex(method, path), (method, path)


async def test_pair_route_is_reachable_while_the_gate_is_closed_and_costs_no_lockout(gate):
    h, client = gate
    body = {"code": "AAAA-BBBB", "device": {"name": "Mac", "client": "mac/0.2.0"}}
    for _ in range(h.svc.auth.max_failures + 3):
        r = await client.post("/v1/dictate/pair", json=body)
        assert r.status_code == 401 and r.json()["error"]["code"] == "bad_code"        # the route's answer, not the gate's
    assert (await client.get("/api/health")).status_code == 401 and not h.svc.auth.locked("192.168.1.50")
    r = await client.get("/api/health", headers={"authorization": _basic("me", PASSWORD)})
    assert r.status_code == 200
