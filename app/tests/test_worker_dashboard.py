"""App-issued worker dashboard session (owner decision 2026-10-27, option 1).

The app signs a 60 s single-use ticket for one worker row so the owner never pastes `WORKER_TOKEN` into the
worker's dashboard. These tests cover the wire format, what the route reveals (a ticket, never the token), and
which rows can get one. The worker's half lives in `worker/cuda/tests/test_dashboard_session.py`.
"""
import base64
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from whisper_app import worker_dashboard as wd
from whisper_app.workers import LOCAL_CUDA_URL

TOKEN = "e" * 32
REMOTE = "http://192.168.1.50:9000/v1"


@pytest.fixture
async def hw(make_harness):
    """A harness whose worker transport never leaves the process (this route never calls the worker anyway)."""
    return await make_harness(worker_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))


async def add_worker(h, *, kind="openai_compatible", url=None, token=TOKEN, name="GPU worker (this machine)"):
    body = {"name": name, "kind": kind, "url": url or LOCAL_CUDA_URL, "enabled": True}
    if token is not None:
        body["token"] = token
    r = await h.client.post("/api/workers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def ticket_from(resp):
    """The signed ticket inside the returned dashboard URL (what the browser would send)."""
    url = urlparse(resp.json()["dashboard_url"])
    return parse_qs(url.query)["ticket"][0]


# ------------------------------------------------------------------ the route
async def test_a_ticket_and_a_dashboard_url_come_back_but_never_the_token(hw):
    row = await add_worker(hw)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["expires_in"] == wd.TICKET_TTL_S == 60
    assert payload["worker"] == {"id": row["id"], "name": row["name"]}
    url = urlparse(payload["dashboard_url"])
    assert url.path == "/dashboard"
    assert list(parse_qs(url.query)) == ["ticket"]
    # the browser-facing host is the one it used (the row says host.docker.internal, which a browser cannot
    # resolve); the worker's port and scheme are kept
    assert (url.scheme, url.hostname, url.port) == ("http", "127.0.0.1", 9000)
    # never the secret, and never cacheable: the body is the only place the ticket lives
    assert TOKEN not in r.text
    assert r.headers["cache-control"] == "no-store"


async def test_the_ticket_verifies_against_the_shared_secret_and_names_the_row(hw):
    row = await add_worker(hw)
    resp = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    payload = wd.verify(TOKEN, ticket_from(resp))
    assert payload is not None
    assert payload["wid"] == row["id"]
    assert payload["jti"] and len(payload["jti"]) > 8
    assert 0 < payload["exp"] - time.time() <= 60
    # a ticket for one worker is meaningless to another: the key is that worker's own token
    assert wd.verify("another-workers-token-value", ticket_from(resp)) is None


async def test_an_unknown_row_is_404_and_a_native_row_has_no_dashboard(hw):
    r = await hw.client.post("/api/workers/nope/dashboard-ticket")
    assert r.status_code == 404
    # the 404 is the same uncacheable answer as 200/409/422: the route never leaks a cacheable refusal
    assert r.headers["cache-control"] == "no-store"
    listing = (await hw.client.get("/api/workers")).json()["workers"]
    mac = [w for w in listing if w["builtin"]][0]
    r = await hw.client.post(f"/api/workers/{mac['id']}/dashboard-ticket")
    assert r.status_code == 409
    assert "no dashboard" in r.json()["error"]


async def test_a_url_with_no_host_is_422_not_a_500(hw):
    """`http://:9000/v1` has a netloc but no host, and `POST /api/workers` accepts it (`_check_url` only asks for an
    http(s) netloc), so a stored row can be unopenable; the ticket must answer 422 like any unusable URL, never an
    unhandled `ValueError` (500).

    The row is created through the store rather than the POST: the POST also probes it, and a host-less URL is not
    something the harness's mock transport can send a request to (the real transport just reports it offline).
    """
    row = hw.svc.workers.create(name="hostless", kind="openai_compatible", url="http://:9000/v1", token=TOKEN)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    assert r.status_code == 422, r.text
    assert "http(s)" in r.json()["error"]
    assert TOKEN not in r.text
    assert r.headers["cache-control"] == "no-store"
    # nothing was signed, so there is no usable link in the answer at all
    assert "dashboard_url" not in r.json()


async def test_a_row_without_a_token_cannot_be_signed_for(hw):
    row = await add_worker(hw, url=REMOTE, token=None)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    assert r.status_code == 409
    assert "no token" in r.json()["error"]


async def test_the_local_row_falls_back_to_worker_token_from_config(hw, settings, monkeypatch):
    """Same rule as `seed_local_cuda_token`: `.env` WORKER_TOKEN fills the app's own GPU row."""
    row = await add_worker(hw, token=None)
    monkeypatch.setattr(hw.svc.settings, "worker_token", TOKEN)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    assert r.status_code == 200, r.text
    assert wd.verify(TOKEN, ticket_from(r))["wid"] == row["id"]


async def test_a_real_host_name_is_kept_in_the_dashboard_url(hw):
    row = await add_worker(hw, url=REMOTE)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket")
    assert r.json()["dashboard_url"].startswith("http://192.168.1.50:9000/dashboard?ticket=")


async def test_a_hostile_host_header_cannot_poison_the_dashboard_url(hw):
    """S1 at the route: the header is ignored when it is not a plain host, so nothing hostile reaches the link."""
    row = await add_worker(hw)
    r = await hw.client.post(f"/api/workers/{row['id']}/dashboard-ticket",
                             headers={"x-forwarded-host": 'evil.example"><script>alert(1)</script>'})
    assert r.status_code == 200, r.text
    assert "evil" not in r.text and "<script" not in r.text
    assert wd.verify(TOKEN, ticket_from(r))["wid"] == row["id"]      # still a real ticket for this row
    url = urlparse(r.json()["dashboard_url"])
    assert url.hostname, r.json()["dashboard_url"]
    assert wd.safe_host(url.hostname) == url.hostname


# ------------------------------------------------------------------ wire format / URL derivation
def test_the_workers_own_format_is_what_the_app_verifies():
    """Mirror of `worker/cuda/server.py::_sign` — the two copies must agree or the owner is locked out."""
    body = base64.urlsafe_b64encode(json.dumps(
        {"v": 1, "wid": "01JROW", "jti": "jti-1", "exp": int(time.time()) + 60},
        separators=(",", ":"), sort_keys=True).encode()).decode().rstrip("=")
    key = hmac.new(TOKEN.encode(), b"whisper-asr:worker-dashboard-ticket:v1", hashlib.sha256).digest()
    sig = base64.urlsafe_b64encode(hmac.new(key, body.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    payload = wd.verify(TOKEN, f"{body}.{sig}")
    assert payload and payload["wid"] == "01JROW"


def test_expired_tampered_and_junk_tickets_are_refused():
    signed = wd.sign(TOKEN, {"v": 1, "wid": "w", "jti": "j", "exp": int(time.time()) + 60})
    assert wd.verify(TOKEN, signed) is not None
    assert wd.verify(TOKEN, signed, now=time.time() + 120) is None                 # expired
    body, _, sig = signed.partition(".")
    forged = base64.urlsafe_b64encode(b'{"exp":9999999999,"jti":"j","v":1,"wid":"other"}').decode().rstrip("=")
    assert wd.verify(TOKEN, f"{forged}.{sig}") is None                             # tampered payload
    for junk in ("", "not-a-ticket", "a.b.c", body, f"{body}.", "x" * 5000, None, 5):
        assert wd.verify(TOKEN, junk) is None, junk
    assert wd.verify("", signed) is None                                           # no secret, no verification


def test_dashboard_origin_substitutes_a_container_alias_and_keeps_a_real_name():
    assert wd.dashboard_origin(LOCAL_CUDA_URL, "192.168.1.50") == "http://192.168.1.50:9000"
    assert wd.dashboard_origin(REMOTE, "127.0.0.1") == "http://192.168.1.50:9000"
    assert wd.dashboard_origin("https://worker.example.com/v1", "") == "https://worker.example.com"   # 443 hidden
    assert wd.dashboard_origin("http://[2001:db8::5]:9000/v1", "") == "http://[2001:db8::5]:9000"
    assert wd.dashboard_origin("http://localhost:9000/v1", "10.0.0.7") == "http://10.0.0.7:9000"
    with pytest.raises(ValueError):
        wd.dashboard_origin("http:///v1", "h")


def test_public_host_ignores_the_app_port_and_honours_a_proxy_header():
    scope = {"type": "http", "headers": [(b"host", b"192.168.1.50:8010")], "method": "GET", "path": "/",
             "query_string": b"", "app": None, "scheme": "http", "server": ("a", 1), "client": ("b", 2),
             "root_path": "", "http_version": "1.1", "asgi": {"version": "3.0"}}
    from starlette.requests import Request
    assert wd.public_host(Request(scope)) == "192.168.1.50"
    scope["headers"] = [(b"host", b"app:8010"), (b"x-forwarded-host", b"app.local")]
    assert wd.public_host(Request(scope)) == "app.local"
    scope["headers"] = [(b"host", b"[2001:db8::5]:8010")]
    assert wd.public_host(Request(scope)) == "2001:db8::5"


def test_a_hostile_host_header_never_becomes_a_host():
    """S1: `Host`/`X-Forwarded-Host` are client-controlled and end up in a URL the console opens — validate them."""
    from starlette.requests import Request
    base = {"type": "http", "method": "GET", "path": "/", "query_string": b"", "app": None, "scheme": "http",
            "server": ("worker-host", 8010), "client": ("b", 2), "root_path": "", "http_version": "1.1",
            "asgi": {"version": "3.0"}}
    for hostile in ('evil.example"><script>', "evil.example/../x", "user@evil.example", "evil example",
                    "evil.example?", "evil\u00e9.example"):
        for header in (b"host", b"x-forwarded-host"):
            request = Request({**base, "headers": [(header, hostile.encode("utf-8"))]})
            host = wd.public_host(request)
            assert host == "worker-host", (header, hostile, host)   # the request's own address, never the header
            # and nothing hostile can reach the link even if a caller passes it straight through
            assert "evil" not in wd.dashboard_origin(LOCAL_CUDA_URL, hostile), hostile
    # a hostile Host on a row that needs no substitution is irrelevant to the origin anyway
    assert wd.dashboard_origin(REMOTE, 'evil.example"><script>') == "http://192.168.1.50:9000"
