"""#50 S1: remote worker setup — the pairing code, the agent's callback, live progress and the served script.

No real second machine is involved: the "worker" is an httpx MockTransport, and the "other machine" is a request
from a LAN address (the app's own client) so the loopback refusals are the real ones.
"""

import logging
import pathlib
import time

import httpx
import pytest

from whisper_app import worker_setup
from whisper_app.auth import AccessAuthMiddleware

LAN = "http://192.168.1.50:8010"
WORKER = "http://192.168.1.60:9000"
REPO_AGENT = pathlib.Path(__file__).resolve().parents[2] / "worker" / "agent" / "install.sh"


@pytest.fixture
def lan(monkeypatch):
    """The app published on the LAN (`APP_BIND=0.0.0.0`), which is what the wizard needs."""
    monkeypatch.setenv("APP_BIND", "0.0.0.0")


def cuda_handler(seen: dict):
    """A minimal CUDA worker: /v1/models, /health, /api/system — and it refuses a missing or wrong token."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.setdefault("auth", []).append(request.headers.get("authorization"))
        if seen.get("token") and request.headers.get("authorization") != f"Bearer {seen['token']}":
            return httpx.Response(401, json={"error": "unauthorized"})
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json={"object": "list", "data": [{"id": "large-v3-turbo"}]})
        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "backend": "cuda", "device": "cuda",
                                             "model": "large-v3-turbo", "models_root": "/models", "max_loaded": 1,
                                             "models": [{"id": "large-v3-turbo", "present": True}]})
        return httpx.Response(404, json={"error": "not found"})

    return handler


async def start_setup(h, **body):
    r = await h.client.post(f"{LAN}/api/workers/setup", json={"target": "nvidia", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def pair(h, payload):
    return await h.client.post(f"{LAN}/api/worker/pair", json=payload)


async def paired(h, setup, phase="checking", token=None, **extra):
    """The agent's first callback (code) or a later one (token). Returns the response."""
    body = {"phase": phase, **extra}
    if token:
        return await h.client.post(f"{LAN}/api/worker/pair", json=body,
                                   headers={"X-Worker-Token": token})
    return await pair(h, {"code": setup["code"], **body})


# --- the code and the command ------------------------------------------------------------------------------------
async def test_create_returns_a_code_a_command_and_the_plain_http_note(h, lan):
    out = await start_setup(h)
    assert out["id"] and out["target"] == "nvidia"
    word, tail = out["code"].split("-")
    assert len(word) == 4 and len(tail) == 4 and out["code"] == out["code"].upper()
    assert "I" not in word and "O" not in word           # no characters that read as 1/0 in a copied command
    assert out["app_url"] == LAN
    assert out["command"] == f"curl -fsSL {LAN}/api/worker/install.sh | sh -s -- --code {out['code']} --app {LAN}"
    assert out["expires_in_s"] == worker_setup.CODE_TTL_S == 30 * 60
    assert out["plain_http"] is True and "plain http" in out["note"].lower()
    assert out["note"].startswith("Plain HTTP on your LAN")


async def test_a_loopback_only_app_refuses_up_front(h, clean_env):
    """The common case: the owner browses localhost while APP_BIND is the default — name the real fix."""
    r = await h.client.post("http://127.0.0.1:9000/api/workers/setup", json={"target": "nvidia"})
    assert r.status_code == 409
    assert "APP_BIND=0.0.0.0" in r.json()["error"] and "make up" in r.json()["error"]
    r = await h.client.post(f"{LAN}/api/workers/setup", json={"target": "nvidia"})
    assert r.status_code == 409 and "APP_BIND=0.0.0.0" in r.json()["error"]


async def test_localhost_is_refused_even_when_the_app_is_published(h, lan):
    r = await h.client.post("http://127.0.0.1:9000/api/workers/setup", json={"target": "nvidia"})
    assert r.status_code == 409
    assert "LAN address" in r.json()["error"]


async def test_a_proxied_https_request_keeps_its_host_and_port(h, monkeypatch):
    """Behind the optional TLS container: APP_BIND stays 127.0.0.1, the forwarded host carries the port."""
    monkeypatch.setenv("APP_BIND", "127.0.0.1")
    r = await h.client.post("http://127.0.0.1:9000/api/workers/setup", json={"target": "nvidia"},
                            headers={"X-Forwarded-Host": "app.local:8443", "X-Forwarded-Proto": "https",
                                     "X-Forwarded-For": "192.168.1.60"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["app_url"] == "https://app.local:8443"
    assert out["plain_http"] is False
    assert out["command"].startswith("curl -fsSL https://app.local:8443/api/worker/install.sh")


async def test_unknown_target_and_a_bad_host_are_refused(h, lan):
    r = await h.client.post(f"{LAN}/api/workers/setup", json={"target": "solaris"})
    assert r.status_code == 422
    r = await h.client.post(f"{LAN}/api/workers/setup", json={"target": "nvidia"},
                            headers={"X-Forwarded-Host": "bad host/../x"})
    assert r.status_code in (409, 422)


# --- the agent's callback ----------------------------------------------------------------------------------------
async def test_the_code_pairs_once_and_issues_a_fresh_token(h, lan):
    setup = await start_setup(h, name="whisper-gpu")
    r = await paired(h, setup, machine={"hostname": "whisper-gpu", "os": "Linux", "gpu": "RTX 3060"})
    assert r.status_code == 200, r.text
    body = r.json()
    token = body["token"]
    assert isinstance(token, str) and len(token) >= 32
    assert token != h.svc.settings.worker_token            # never this app's own worker token
    assert body["phase"] == "installing"
    # the code is never echoed, and the issued token is not a code
    assert setup["code"] not in r.text and "code" not in body

    # a second callback carrying only the code is refused: the code is single use
    again = await paired(h, setup, phase="installing")
    assert again.status_code == 409
    assert "already been used" in again.json()["error"]

    # the issued token is the credential from then on (header, and the bearable spelling)
    later = await paired(h, setup, phase="starting", token=token)
    assert later.status_code == 200 and later.json()["phase"] == "starting"
    bearer = await h.client.post(f"{LAN}/api/worker/pair", json={"phase": "starting"},
                                 headers={"Authorization": f"Bearer {token}"})
    assert bearer.status_code == 200


async def test_a_wrong_code_is_401_and_never_echoed(h, lan):
    setup = await start_setup(h)
    r = await pair(h, {"code": "NOPE-0000", "phase": "checking"})
    assert r.status_code == 401
    assert "not valid" in r.json()["error"]
    assert setup["code"] not in r.text
    r = await pair(h, {"phase": "checking"})
    assert r.status_code == 401


async def test_pairing_is_rate_limited_per_address(h, lan):
    for _ in range(worker_setup.PAIR_LIMIT):
        await pair(h, {"code": "NOPE-0000"})
    r = await pair(h, {"code": "NOPE-0000"})
    assert r.status_code == 429
    assert "minute" in r.json()["error"]


async def test_a_paired_agents_reports_are_not_rate_limited(h, lan):
    """W1: a real install ticks ~1/s for minutes; the issued token is not guessable, so it has no budget."""
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    for _ in range(worker_setup.PAIR_LIMIT * 2):
        r = await paired(h, setup, phase="downloading", token=token, pct=40)
        assert r.status_code == 200, r.text
    # the code path from the same address still has its whole budget, minus the successful pair itself
    for _ in range(worker_setup.PAIR_LIMIT - 1):
        assert (await pair(h, {"code": "NOPE-0000"})).status_code == 401
    assert (await pair(h, {"code": "NOPE-0000"})).status_code == 429


async def test_a_wrong_token_is_still_counted(h, lan):
    """Guessing a 43-character token must not be free, even though a *correct* one is not counted."""
    for _ in range(worker_setup.PAIR_LIMIT):
        r = await h.client.post(f"{LAN}/api/worker/pair", json={"phase": "installing"},
                                headers={"X-Worker-Token": "not-the-token"})
        assert r.status_code == 401
    r = await h.client.post(f"{LAN}/api/worker/pair", json={"phase": "installing"},
                            headers={"X-Worker-Token": "not-the-token"})
    assert r.status_code == 429


async def test_the_optional_access_password_does_not_block_the_agent(h, lan):
    """An agent on another machine cannot answer a password prompt: the code is that call's own credential."""
    h.svc.auth.set_password("hunter22")
    try:
        setup = await start_setup(h)     # reached over loopback, which the password always allows
        # the same app, as seen by the other machine (not loopback): /api/workers is refused, pairing is not
        transport = httpx.ASGITransport(app=h.app, client=("192.168.1.60", 5555))
        async with httpx.AsyncClient(transport=transport, base_url=LAN) as remote:
            assert (await remote.get("/api/workers")).status_code == 401
            r = await remote.post("/api/worker/pair", json={"code": setup["code"], "phase": "checking"})
            assert r.status_code == 200, r.text
            assert r.json()["token"]
            script = await remote.get("/api/worker/install.sh")
            assert script.status_code in (200, 503)     # 503 = the script is not in this build; never 401
    finally:
        h.svc.auth.clear_password()


def test_the_exemptions_are_exact_paths():
    assert AccessAuthMiddleware._exempt("GET", "/v1/models")
    assert AccessAuthMiddleware._exempt("GET", "/api/worker/install.sh")
    assert AccessAuthMiddleware._exempt("POST", "/api/worker/pair")
    assert not AccessAuthMiddleware._exempt("GET", "/api/worker/pair")
    assert not AccessAuthMiddleware._exempt("POST", "/api/worker/install.sh")
    assert not AccessAuthMiddleware._exempt("GET", "/api/worker/install.sh/extra")
    assert not AccessAuthMiddleware._exempt("GET", "/api/workers")


# --- live progress -----------------------------------------------------------------------------------------------
async def test_progress_reports_the_six_steps_and_never_moves_backwards(h, lan):
    setup = await start_setup(h)
    sid = setup["id"]

    def steps(p):
        return [(s["n"], s["name"], s["state"]) for s in p["steps"]]

    p = (await h.client.get(f"{LAN}/api/workers/setup/{sid}")).json()
    assert p["phase"] == "waiting" and p["step"] == 1
    assert [s[1] for s in steps(p)] == list(worker_setup.STEP_NAMES)
    assert [s[2] for s in steps(p)] == ["current", "pending", "pending", "pending", "pending", "pending"]
    assert p["log_tail"] == [] and p["worker"] is None and p["error"] is None
    assert "code" not in p and "token" not in p

    token = (await paired(h, setup, phase="checking", log=["one", "two"],
                          machine={"hostname": "whisper-gpu", "os": "Linux"})).json()["token"]
    p = (await h.client.get(f"{LAN}/api/workers/setup/{sid}")).json()
    assert p["phase"] == "installing" and p["step"] == 1
    assert [s[2] for s in steps(p)][:2] == ["current", "pending"]
    assert p["log_tail"] == ["one", "two"]
    assert p["machine"]["hostname"] == "whisper-gpu"

    await paired(h, setup, phase="installing", token=token, detail="pulling the image")
    p = (await h.client.get(f"{LAN}/api/workers/setup/{sid}")).json()
    assert p["step"] == 2 and [s[2] for s in steps(p)][:3] == ["done", "current", "pending"]
    assert p["steps"][1]["detail"] == "pulling the image"

    await paired(h, setup, phase="starting", token=token, detail="container up")
    p = (await h.client.get(f"{LAN}/api/workers/setup/{sid}")).json()
    assert p["phase"] == "starting" and p["step"] == 3

    # a stale report must not push the card backwards
    await paired(h, setup, phase="checking", token=token)
    p = (await h.client.get(f"{LAN}/api/workers/setup/{sid}")).json()
    assert p["step"] == 3
    assert p["elapsed_s"] >= 0 and p["expires_in_s"] > 0


async def test_the_log_tail_keeps_only_the_last_four_lines(h, lan):
    setup = await start_setup(h)
    await paired(h, setup, phase="installing", log=["one", "two", "three", "four", "five", "six"])
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["log_tail"] == ["three", "four", "five", "six"]


async def test_an_unknown_setup_is_404(h, lan):
    assert (await h.client.get(f"{LAN}/api/workers/setup/nope")).status_code == 404
    assert (await h.client.post(f"{LAN}/api/workers/setup/nope/cancel")).status_code == 404


async def test_a_spoofed_forwarded_for_does_not_count_as_a_proxy(h, clean_env):
    """Only `X-Forwarded-Host` is evidence of a proxy — `X-Forwarded-For` is one header any client can invent."""
    r = await h.client.post(f"{LAN}/api/workers/setup", json={"target": "nvidia"},
                            headers={"X-Forwarded-For": "192.168.1.60", "X-Real-IP": "192.168.1.60"})
    assert r.status_code == 409 and "APP_BIND=0.0.0.0" in r.json()["error"]


async def test_a_bad_phase_does_not_burn_the_code(h, lan):
    """A typo in `phase` must be refused before the code is consumed (review suggestion)."""
    setup = await start_setup(h)
    r = await pair(h, {"code": setup["code"], "phase": "instaling"})
    assert r.status_code == 422 and "phase must be" in r.json()["error"]
    r = await paired(h, setup, phase="checking")
    assert r.status_code == 200 and r.json()["token"]


async def test_cancel_is_a_no_op_on_a_finished_setup(h, lan):
    """Cancel on `failed`/`done` changes nothing: that setup is already over."""
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    await paired(h, setup, phase="failed", token=token, error="no GPU on that machine")
    r = await h.client.post(f"{LAN}/api/workers/setup/{setup['id']}/cancel")
    assert r.status_code == 200
    assert r.json()["phase"] == "failed" and r.json()["error"] == "no GPU on that machine"


async def test_a_failure_at_step_six_stays_at_step_six(h, lan, fast_verify):
    """The verification failure moves to `max(step, 4)`: a `ready` after `testing` fails at 6, never back at 4."""
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    await paired(h, setup, phase="testing", token=token)
    assert (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()["step"] == 6
    h.svc.pool.transport = httpx.MockTransport(refuse)      # rebuilt clients use it
    out = (await paired(h, setup, phase="ready", token=token, url=WORKER)).json()
    assert out["verified"] is False
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "failed" and p["step"] == 6
    assert [s["state"] for s in p["steps"]] == ["done"] * 5 + ["failed"]


async def test_the_posted_log_is_capped(h, lan):
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="installing")).json()["token"]
    await paired(h, setup, phase="installing", token=token, log=["x" * 5000 for _ in range(50)])
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert len(p["log_tail"]) <= worker_setup.LOG_LINES
    assert all(len(line) <= worker_setup.MAX_LINE for line in p["log_tail"])


async def test_the_rate_limit_table_is_bounded(h, lan, monkeypatch):
    """W3: many source addresses (an IPv6 scan) must not grow the table — prune by newest hit, then hard-cap."""
    class Clock:
        def __init__(self, now):
            self.now = now

        def time(self):
            return self.now

    monkeypatch.setattr(worker_setup, "PAIR_TRACKED_MAX", 5)
    store = h.app.state.worker_setup
    for i in range(50):
        store.note_hit(f"2001:db8::{i}")
    assert len(store._hits) <= 5
    # an entry that stopped calling is dead as a whole once its newest hit leaves the window
    monkeypatch.setattr(worker_setup, "time", Clock(time.time() + worker_setup.PAIR_WINDOW_S + 5))
    store.note_hit("198.51.100.7")
    assert set(store._hits) == {"198.51.100.7"}


# --- ready: verified from this app, added but not made the default -------------------------------------------
async def test_ready_is_verified_from_the_app_and_adds_a_worker_that_is_not_the_default(make_harness, lan):
    seen: dict = {}
    h = await make_harness(worker_transport=httpx.MockTransport(cuda_handler(seen)))
    setup = await start_setup(h, name="whisper-gpu")
    first = await paired(h, setup, phase="checking", machine={"hostname": "whisper-gpu", "os": "Linux"})
    token = first.json()["token"]
    seen["token"] = token                       # from now on the fake worker refuses anything else
    before_default = h.svc.workers.default()["id"]

    await paired(h, setup, phase="registering", token=token, url=WORKER)
    r = await paired(h, setup, phase="ready", token=token, url=WORKER)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["verified"] is True and out["worker"]["status"] == "ready"
    assert out["worker_url_hint"] == f"{WORKER}/v1"

    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "done" and p["step"] == 6
    assert [s["state"] for s in p["steps"]] == ["done"] * 6
    assert p["worker"]["url"] == f"{WORKER}/v1"
    assert p["error"] is None

    rows = {w["id"]: w for w in (await h.client.get("/api/workers")).json()["workers"]}
    row = rows[p["worker"]["id"]]
    assert row["kind"] == "openai_compatible" and row["url"] == f"{WORKER}/v1"
    assert row["is_default"] is False
    assert h.svc.workers.default()["id"] == before_default      # 50d: never made the default by itself
    # the app really sent the token it issued
    assert f"Bearer {token}" in seen["auth"]

    # a late report must not reopen a finished setup
    await paired(h, setup, phase="installing", token=token)
    assert (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()["phase"] == "done"


@pytest.fixture
def fast_verify(monkeypatch):
    """One verification attempt instead of two (the retry sleeps a second)."""
    monkeypatch.setattr(worker_setup, "VERIFY_TRIES", 1)


async def test_a_worker_the_app_cannot_reach_is_failed_and_no_row_is_added(make_harness, lan, fast_verify):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    h = await make_harness(worker_transport=httpx.MockTransport(refuse))
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    r = await paired(h, setup, phase="ready", token=token, url=WORKER)
    assert r.status_code == 200
    out = r.json()
    assert out["verified"] is False and "can't reach it" in out["error"]
    assert "9000" in out["error"]                     # the port to open
    assert "firewall" in out["error"]
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "failed" and p["step"] == 4
    assert p["worker"] is None and p["error"]
    assert [w["url"] for w in (await h.client.get("/api/workers")).json()["workers"]].count(
        f"{WORKER}/v1") == 0


async def test_a_rejected_token_is_named_as_auth_not_as_a_firewall(make_harness, lan, fast_verify):
    """W2: a 401 from the worker has nothing to do with ports — say so."""
    seen: dict = {"token": "a-different-token"}          # the fake worker refuses anything else
    h = await make_harness(worker_transport=httpx.MockTransport(cuda_handler(seen)))
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    r = await paired(h, setup, phase="ready", token=token, url=WORKER)
    out = r.json()
    assert out["verified"] is False
    assert "rejected the token" in out["error"]
    assert "WORKER_TOKEN" in out["error"] and "firewall" not in out["error"]
    assert (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()["phase"] == "failed"


async def test_a_5xx_worker_is_reported_as_an_error(make_harness, lan, fast_verify):
    def broken(request):
        return httpx.Response(503, json={"error": "starting up"})

    h = await make_harness(worker_transport=httpx.MockTransport(broken))
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    out = (await paired(h, setup, phase="ready", token=token, url=WORKER)).json()
    assert out["verified"] is False
    assert "answered with an error" in out["error"] and "firewall" not in out["error"]
    assert "logs" in out["error"]


async def test_a_server_that_404s_everything_is_not_accepted_as_a_worker(make_harness, lan, fast_verify):
    """W3: reachable is not the same as being a worker (`probe()` tolerates a 404 on /v1/models)."""
    def nothing(request):
        return httpx.Response(404, json={"detail": "Not Found"})

    h = await make_harness(worker_transport=httpx.MockTransport(nothing))
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    out = (await paired(h, setup, phase="ready", token=token, url=WORKER)).json()
    assert out["verified"] is False
    assert "does not look like a worker" in out["error"]
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "failed" and p["worker"] is None
    assert f"{WORKER}/v1" not in [w["url"] for w in (await h.client.get("/api/workers")).json()["workers"]]


async def test_a_plain_openai_server_is_still_accepted(make_harness, lan, fast_verify):
    """The check above must not reject a real foreign STT server: a JSON 200 on /v1/models is enough."""
    def bare(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [{"id": "whisper-1"}]})
        return httpx.Response(404, json={"detail": "Not Found"})

    h = await make_harness(worker_transport=httpx.MockTransport(bare))
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    out = (await paired(h, setup, phase="ready", token=token, url=WORKER)).json()
    assert out["verified"] is True and out["worker"]["status"] == "ready"


async def test_a_failed_setup_is_frozen_like_a_done_one(h, lan):
    """D3: `failed` is terminal — a later report cannot reopen it (the docs promise a new command)."""
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    await paired(h, setup, phase="failed", token=token, error="no GPU on that machine")
    await paired(h, setup, phase="starting", token=token)
    await paired(h, setup, phase="ready", token=token, url=WORKER)
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "failed" and p["error"] == "no GPU on that machine"


async def test_ready_without_a_url_or_with_a_bad_one_fails(h, lan):
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    r = await paired(h, setup, phase="ready", token=token)
    assert r.json()["verified"] is False and "where it is" in r.json()["error"]

    setup2 = await start_setup(h)
    token2 = (await paired(h, setup2, phase="checking")).json()["token"]
    r = await paired(h, setup2, phase="ready", token=token2, url="not-a-url")
    assert r.json()["verified"] is False


# --- cancel and expiry -----------------------------------------------------------------------------------------
async def test_cancel_stops_waiting_and_kills_the_code(h, lan):
    setup = await start_setup(h)
    r = await h.client.post(f"{LAN}/api/workers/setup/{setup['id']}/cancel")
    assert r.status_code == 200
    assert r.json()["phase"] == "cancelled"
    assert r.json()["detail"] is None and r.json()["worker"] is None
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "cancelled"
    assert [s["state"] for s in p["steps"]] == ["pending"] * 6
    # the printed code is dead
    r = await paired(h, setup, phase="checking")
    assert r.status_code == 401
    assert setup["code"] not in r.text


async def test_cancel_after_pairing_refuses_the_agents_token(h, lan):
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    await h.client.post(f"{LAN}/api/workers/setup/{setup['id']}/cancel")
    r = await paired(h, setup, phase="starting", token=token)
    assert r.status_code == 409 and "cancelled" in r.json()["error"]


async def test_an_expired_code_is_refused_and_reported_as_expired(h, lan):
    setup = await start_setup(h)
    h.app.state.worker_setup.get(setup["id"]).expires_at = time.time() - 1
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "expired" and p["expires_in_s"] == 0 and p["error"]
    r = await paired(h, setup, phase="checking")
    assert r.status_code == 401
    assert "expired" in r.json()["error"]


async def test_a_running_setup_does_not_expire_mid_install(h, lan):
    setup = await start_setup(h)
    token = (await paired(h, setup, phase="checking")).json()["token"]
    h.app.state.worker_setup.get(setup["id"]).expires_at = time.time() - 1
    p = (await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")).json()
    assert p["phase"] == "installing"
    assert (await paired(h, setup, phase="starting", token=token)).status_code == 200


# --- the script itself ------------------------------------------------------------------------------------------
async def test_the_agent_script_is_served_as_a_shell_script_and_never_cached(h, lan):
    if REPO_AGENT.is_file():
        target = REPO_AGENT
    else:                                   # host run without the repo mounted at /worker: a stand-in body
        target = pathlib.Path(h.svc.settings.data_dir) / "install.sh"
        target.write_text("#!/bin/sh\necho stub\n")
    h.svc.settings.worker_agent_script = str(target)
    r = await h.client.get(f"{LAN}/api/worker/install.sh")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/x-shellscript")
    assert r.headers["cache-control"] == "no-store"
    assert r.text.startswith("#!/bin/sh")
    if target is REPO_AGENT:
        assert "api/worker/pair" in r.text and "--allow-packages" in r.text


async def test_a_build_without_the_script_says_so(h, lan):
    h.svc.settings.worker_agent_script = "/nonexistent/install.sh"
    r = await h.client.get(f"{LAN}/api/worker/install.sh")
    assert r.status_code == 503
    assert "worker/agent/install.sh" in r.json()["error"]


# --- nothing secret leaks ---------------------------------------------------------------------------------------
async def test_neither_the_code_nor_the_token_is_logged_or_served(h, lan, caplog):
    caplog.set_level(logging.DEBUG)
    setup = await start_setup(h)
    r = await paired(h, setup, phase="checking", log=["checking"])
    token = r.json()["token"]
    r = await paired(h, setup, phase="starting", token=token)
    progress = await h.client.get(f"{LAN}/api/workers/setup/{setup['id']}")
    await h.client.post(f"{LAN}/api/workers/setup/{setup['id']}/cancel")

    blob = "\n".join(rec.getMessage() for rec in caplog.records)
    assert setup["code"] not in blob
    assert token not in blob
    assert setup["code"] not in progress.text
    assert token not in progress.text
    assert "code" not in progress.json() and "token" not in progress.json()
    assert "code" not in r.json()


# --- #50 S3: the worker bundle a Mac without a worker installs ----------------------------------------------------
import hashlib  # noqa: E402
import io  # noqa: E402
import tarfile  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
BUNDLE_NAMES = sorted(name for name, _mode in worker_setup.BUNDLE_FILES)


@pytest.fixture
def bundle_dir(h, tmp_path):
    """A hermetic bundle folder with one distinct body per member (never the real worker.py)."""
    root = tmp_path / "bundle"
    for name in BUNDLE_NAMES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {name}\n")
    h.svc.settings.worker_agent_bundle = str(root)
    return root


async def mac_token(h):
    setup = await start_setup(h, target="mac")
    return setup, (await paired(h, setup, phase="checking")).json()["token"]


async def get_bundle(h, token=None):
    headers = {"X-Worker-Token": token} if token else {}
    return await h.client.get(f"{LAN}/api/worker/bundle.tar.gz", headers=headers)


def members(blob: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        return {m.name: (m, tar.extractfile(m).read()) for m in tar.getmembers()}


async def test_the_bundle_needs_the_token_a_live_mac_setup_was_issued(h, lan, bundle_dir):
    assert (await get_bundle(h)).status_code == 401
    assert (await get_bundle(h, "not-the-token")).status_code == 401
    setup = await start_setup(h, target="mac")
    assert (await get_bundle(h, setup["code"])).status_code == 401           # the code is not the token
    setup, token = await mac_token(h)
    r = await get_bundle(h, token)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/gzip"
    assert r.headers["cache-control"] == "no-store"
    # the Authorization header works as it does for the pairing callback
    r2 = await h.client.get(f"{LAN}/api/worker/bundle.tar.gz", headers={"Authorization": f"Bearer {token}"})
    assert r2.status_code == 200


async def test_a_wrong_bundle_token_counts_against_the_pairing_rate_limit(h, lan, bundle_dir):
    for _ in range(worker_setup.PAIR_LIMIT):
        assert (await get_bundle(h, "not-the-token")).status_code == 401
    assert (await get_bundle(h, "not-the-token")).status_code == 429
    assert (await pair(h, {"code": "NOPE-0000"})).status_code == 429          # the same budget as /api/worker/pair


async def test_a_valid_bundle_token_is_not_counted(h, lan, bundle_dir):
    _setup, token = await mac_token(h)
    for _ in range(worker_setup.PAIR_LIMIT * 2):
        assert (await get_bundle(h, token)).status_code == 200


async def test_only_a_mac_setup_gets_the_bundle_and_a_cancelled_one_does_not(h, lan, bundle_dir):
    setup = await start_setup(h, target="nvidia")
    nvidia_token = (await paired(h, setup, phase="checking")).json()["token"]
    assert (await get_bundle(h, nvidia_token)).status_code == 403
    mac, token = await mac_token(h)
    await h.client.post(f"{LAN}/api/workers/setup/{mac['id']}/cancel")
    assert (await get_bundle(h, token)).status_code == 409


async def test_a_finished_or_expired_setup_no_longer_gets_the_bundle(h, lan, bundle_dir):
    setup, token = await mac_token(h)
    assert (await get_bundle(h, token)).status_code == 200
    await paired(h, setup, phase="failed", token=token, error="no space left")
    assert (await get_bundle(h, token)).status_code == 409                      # failed
    setup2, token2 = await mac_token(h)
    h.app.state.worker_setup.get(setup2["id"]).expires_at = time.time() - 1
    assert (await get_bundle(h, token2)).status_code == 409                     # expired


async def test_the_built_bundle_is_cached_until_a_file_changes(h, lan, bundle_dir):
    first = worker_setup.build_bundle(str(bundle_dir))
    assert worker_setup.build_bundle(str(bundle_dir)) is first
    (bundle_dir / "worker" / "worker.py").write_text("# changed again, longer\n")
    assert worker_setup.build_bundle(str(bundle_dir)) is not first


async def test_the_bundle_holds_exactly_the_listed_files_with_the_right_modes(h, lan, bundle_dir):
    (bundle_dir / "worker" / "stray-secret.env").write_text("TOKEN=nope\n")      # never walked into the tar
    _setup, token = await mac_token(h)
    r = await get_bundle(h, token)
    found = members(r.content)
    assert sorted(found) == sorted(["BUNDLE_VERSION", *BUNDLE_NAMES])
    for name, mode in worker_setup.BUNDLE_FILES:
        info, data = found[name]
        assert info.mode == mode and info.mtime == 0 and info.uid == 0 and info.gid == 0 and info.isfile()
        assert data == f"# {name}\n".encode()
    assert not any(n.startswith("/") or ".." in n.split("/") for n in found)     # nothing the agent must refuse
    assert found["worker/run-worker.sh"][0].mode == 0o755
    version = found["BUNDLE_VERSION"][1].decode().strip()
    assert r.headers["x-bundle-version"] == version and len(version) == 64


async def test_the_bundle_is_byte_stable_and_its_hash_header_matches(h, lan, bundle_dir):
    _setup, token = await mac_token(h)
    a = await get_bundle(h, token)
    b = await get_bundle(h, token)
    assert a.content == b.content
    assert a.headers["x-bundle-sha256"] == hashlib.sha256(a.content).hexdigest()
    assert a.headers["x-bundle-version"] == b.headers["x-bundle-version"]
    (bundle_dir / "worker" / "worker.py").write_text("# changed\n")
    c = await get_bundle(h, token)
    assert c.headers["x-bundle-version"] != a.headers["x-bundle-version"]      # a new image = a new version


async def test_a_build_without_the_bundle_says_so(h, lan, bundle_dir):
    _setup, token = await mac_token(h)
    (bundle_dir / "worker" / "paired_tokens.py").unlink()
    r = await get_bundle(h, token)
    assert r.status_code == 503 and "bundle" in r.json()["error"]
    h.svc.settings.worker_agent_bundle = "/nonexistent"
    assert (await get_bundle(h, token)).status_code == 503


async def test_the_access_password_never_blocks_the_bundle_but_the_token_still_does(h, lan, bundle_dir):
    _setup, token = await mac_token(h)
    h.svc.auth.set_password("hunter22")
    try:
        transport = httpx.ASGITransport(app=h.app, client=("192.168.1.60", 5555))
        async with httpx.AsyncClient(transport=transport, base_url=LAN) as remote:
            assert (await remote.get("/api/worker/bundle.tar.gz")).json()["error"] == "a pairing token is required"
            ok = await remote.get("/api/worker/bundle.tar.gz", headers={"X-Worker-Token": token})
            assert ok.status_code == 200
    finally:
        h.svc.auth.clear_password()


def test_the_bundle_exemption_is_one_exact_get_path():
    assert AccessAuthMiddleware._exempt("GET", "/api/worker/bundle.tar.gz")
    assert not AccessAuthMiddleware._exempt("POST", "/api/worker/bundle.tar.gz")
    assert not AccessAuthMiddleware._exempt("GET", "/api/worker/bundle.tar.gz/x")
    assert not AccessAuthMiddleware._exempt("GET", "/api/worker/bundle")


def test_every_bundle_member_exists_in_the_repo_and_is_copied_by_the_dockerfile():
    worker_dir = REPO_ROOT / "worker"
    dockerfile = REPO_ROOT / "app" / "Dockerfile"
    if not (worker_dir / "worker.py").is_file() or not dockerfile.is_file():
        pytest.skip("the repository tree is not mounted here")
    text = dockerfile.read_text()
    for name in BUNDLE_NAMES:
        assert (REPO_ROOT / name).is_file(), name
        assert pathlib.PurePosixPath(name).name in text, f"{name} is not COPYed into the image"
    bundle = worker_setup.build_bundle(str(REPO_ROOT))[0]                      # the real files build a real tarball
    assert "worker/paired_tokens.py" in members(bundle)
