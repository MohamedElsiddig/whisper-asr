"""P12 S3: server-mode Microsoft / Google sign-in (redirect check, single-use state, PKCE), the Graph / Google
mappers (shared vectors), sync with refresh, reauth and back-off, and that no token reaches a response or a log.
Fake providers only (fake_oauth.py): no real Microsoft / Google, no real client id."""
import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from fake_oauth import BASES, FakeProviders
from test_dictate_remote import lan, shared
from whisper_app import calendar_oauth, calendars
from whisper_app.calendars import iso

REDIRECT = "http://127.0.0.1:53682/"
SECRETS = ("RT-secret-1", "AT-1", "AT-2", "good-code", "<client-secret>")
NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture
async def prov(settings, make_harness):
    for k, v in BASES.items():
        setattr(settings, k, v)
    fake = FakeProviders()
    h = await make_harness()
    h.svc.calendars.transport = fake.transport
    h.fake = fake
    return h


async def sign_in(h, provider="google", redirect=REDIRECT, code="good-code"):
    r = await h.client.post("/api/calendars/oauth/start", json={"provider": provider, "redirect_uri": redirect})
    assert r.status_code == 201, r.text
    q = parse_qs(urlsplit(r.json()["auth_url"]).query)
    url = f"{redirect}?code={code}&state={q['state'][0]}"
    return r.json(), q, await h.client.post("/api/calendars/oauth/finish", json={"flow_id": r.json()["flow_id"], "url": url})


# ---------------------------------------------------------------------------------------------- PKCE + redirect
def test_pkce_s256_rfc7636_vector():
    assert calendar_oauth.pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == \
        "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.mark.parametrize("uri", ["http://localhost:8080/", "http://127.0.0.1:1/", "http://[::1]:53682/"])
def test_redirect_ok(uri):
    calendar_oauth.check_redirect(uri)


@pytest.mark.parametrize("uri", [
    "https://127.0.0.1:8080/", "http://127.0.0.1/", "http://127.0.0.1:8080/cb", "http://127.0.0.1:8080",
    "http://evil.example.com:8080/", "http://127.0.0.1.evil.com:8080/", "http://localhost:8080/?x=1",
    "http://user@127.0.0.1:8080/", "http://127.0.0.1:0/", "http://127.0.0.1:99999/", "not a url", ""])
async def test_bad_redirect_is_refused(prov, uri):
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": uri})
    assert r.status_code == 422 and r.json()["code"] == "bad_redirect"


async def test_start_shapes_the_auth_url(prov):
    ms, q, _ = await sign_in(prov, "microsoft", "http://localhost:53682/")
    assert ms["expires_in"] == 600 and ms["auth_url"].startswith(f"https://login.fake/common/oauth2/v2.0/authorize?")
    assert q["scope"] == ["User.Read Calendars.Read offline_access"] and q["code_challenge_method"] == ["S256"]
    assert q["client_id"] == ["<client-id>"] and q["redirect_uri"] == ["http://localhost:53682/"]
    _, g, _ = await sign_in(prov, "google")
    assert g["scope"] == ["https://www.googleapis.com/auth/calendar.events.readonly"] and "client_secret" not in g


async def test_not_configured(settings, make_harness):
    h = await make_harness()
    r = await h.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
    assert r.status_code == 409 and r.json()["code"] == "not_configured"
    assert (await h.client.get("/api/calendars/oauth/config")).json() == {"microsoft": None, "google": None}


async def test_oauth_config(prov):
    r = await prov.client.get("/api/calendars/oauth/config")
    assert r.headers["cache-control"] == "no-store"
    assert r.json() == {"microsoft": {"client_id": "<client-id>", "tenant": "common"},
                        "google": {"client_id": "<client-id>", "client_secret": "<client-secret>"}}


async def test_oauth_config_never_opens_to_a_wak_key(settings, make_harness, monkeypatch):
    for k, v in BASES.items():
        setattr(settings, k, v)
    settings.auth_trust_loopback, settings.auth_pbkdf2_iterations = False, 1000
    h = await make_harness()
    h.svc.auth.set_password("correct horse battery")
    _, key = h.svc.api_keys.create("phone", ["v1"])
    async with lan(h.app, key=key) as c:
        assert (await c.get("/api/calendars/oauth/config")).status_code == 401
    async with lan(h.app, basic="correct horse battery") as c:
        assert (await c.get("/api/calendars/oauth/config")).status_code == 200


# ---------------------------------------------------------------------------------------------- finish
async def test_finish_creates_the_account_without_a_token_in_sight(prov, caplog):
    caplog.set_level(logging.DEBUG)
    flow, q, r = await sign_in(prov)
    assert r.status_code == 201
    acc = r.json()
    assert acc["held"] == "server" and acc["kind"] == "google" and acc["account_hint"] == "owner@example.com"
    assert acc["scopes"] == ["calendar.events.readonly"] and acc["device"] is None
    form = prov.fake.forms[0]                                   # PKCE: the verifier matches the challenge sent out
    assert calendar_oauth.pkce_challenge(form["code_verifier"]) == q["code_challenge"][0]
    assert form["redirect_uri"] == REDIRECT and form["client_secret"] == "<client-secret>"
    if task := prov.svc.calendars._tasks.get(acc["id"]):         # let the first sync run
        await task
    listing = (await prov.client.get("/api/calendars")).text
    for secret in SECRETS:
        assert secret not in r.text and secret not in listing and secret not in caplog.text


async def test_state_is_single_use_and_checked(prov):
    flow, q, _ = await sign_in(prov)
    again = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": flow["flow_id"],
                                                                         "url": f"{REDIRECT}?code=good-code&state={q['state'][0]}"})
    assert again.status_code == 410 and again.json()["code"] == "flow_expired"
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
    bad = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": r.json()["flow_id"],
                                                                       "url": f"{REDIRECT}?code=good-code&state=wrong"})
    assert bad.status_code == 400 and bad.json()["code"] == "state_mismatch"
    spent = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": r.json()["flow_id"], "url": REDIRECT})
    assert spent.status_code == 410                              # spent on the first call, right or wrong


@pytest.mark.parametrize("url", ["http://127.0.0.1:53683/", "http://localhost:53682/", "http://127.0.0.1:53682/x",
                                 "https://127.0.0.1:53682/", "http://127.0.0.1:53682.evil.com/"])
async def test_finish_compares_the_redirect_exactly(prov, url):
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
    state = parse_qs(urlsplit(r.json()["auth_url"]).query)["state"][0]
    bad = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": r.json()["flow_id"],
                                                                       "url": f"{url}?code=good-code&state={state}"})
    assert bad.status_code == 400 and bad.json()["code"] == "state_mismatch" and not prov.fake.forms


async def test_flow_expires_after_ten_minutes(prov):
    clock = [1000.0]
    prov.svc.calendars.oauth.clock = lambda: clock[0]
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
    state = parse_qs(urlsplit(r.json()["auth_url"]).query)["state"][0]
    clock[0] += 601
    late = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": r.json()["flow_id"],
                                                                        "url": f"{REDIRECT}?code=good-code&state={state}"})
    assert late.status_code == 410 and late.json()["code"] == "flow_expired"


async def test_denied_and_provider_errors(prov):
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "microsoft",
                                                                   "redirect_uri": "http://localhost:5/"})
    state = parse_qs(urlsplit(r.json()["auth_url"]).query)["state"][0]
    denied = await prov.client.post("/api/calendars/oauth/finish", json={
        "flow_id": r.json()["flow_id"], "url": f"http://localhost:5/?error=access_denied&state={state}"})
    assert denied.status_code == 400 and denied.json()["code"] == "denied"
    prov.fake.token_error = (500, {"error": "server_error", "detail": "RT-secret-1"})
    _, _, bad = await sign_in(prov, "microsoft", "http://localhost:5/")
    assert bad.status_code == 502 and bad.json()["code"] == "provider_error" and "RT-secret" not in bad.text


async def test_same_account_again_updates_tokens(prov):
    _, _, first = await sign_in(prov)
    prov.fake.refresh_token = "RT-secret-2"
    _, _, second = await sign_in(prov)
    assert first.status_code == 201 and second.status_code == 200 and second.json()["id"] == first.json()["id"]
    assert len((await prov.client.get("/api/calendars")).json()["accounts"]) == 1
    row = prov.svc.db.one("SELECT secret, status FROM calendar_accounts")
    assert row["secret"] == "RT-secret-2"


# ---------------------------------------------------------------------------------------------- mappers
@pytest.mark.parametrize("name,fn", [("calendar_graph.json", calendar_oauth.map_graph),
                                     ("calendar_google.json", calendar_oauth.map_google)])
def test_mappers_match_the_shared_vectors(name, fn):
    cases = json.loads(shared(name).read_text())["cases"]
    assert len(cases) >= 4
    for case in cases:
        assert fn(case["input"]) == case["expected"], case["name"]


# ---------------------------------------------------------------------------------------------- sync
async def account(h, kind="google"):
    _, _, r = await sign_in(h, kind, "http://localhost:5/" if kind == "microsoft" else REDIRECT)
    if task := h.svc.calendars._tasks.get(r.json()["id"]):        # the first sync
        await task
    return r.json()["id"]


def row(h, account_id):
    return h.svc.db.one("SELECT * FROM calendar_accounts WHERE id=?", (account_id,))


def g_event(uid="a", start=NOW + timedelta(hours=1)):
    return {"id": uid, "summary": "Call", "status": "confirmed", "start": {"dateTime": iso(start)},
            "end": {"dateTime": iso(start + timedelta(hours=1))}}


async def test_server_sync_google_and_graph(prov):
    prov.fake.google_items = [g_event("a")]
    gid = await account(prov)
    await prov.svc.calendars.sync(gid)
    assert [e["uid"] for e in calendars.events_between(prov.svc.db, NOW, NOW + timedelta(days=1))] == ["a"]
    prov.fake.graph_items = [{"id": "m1", "subject": "Sync", "start": {"dateTime": iso(NOW + timedelta(hours=2))[:-1] + ".0000000"},
                              "end": {"dateTime": iso(NOW + timedelta(hours=3))[:-1] + ".0000000"}, "attendees": []}]
    mid = await account(prov, "microsoft")
    await prov.svc.calendars.sync(mid)
    assert {e["uid"] for e in calendars.events_between(prov.svc.db, NOW, NOW + timedelta(days=1))} == {"a", "m1"}
    paths = [(r.url.host, r.url.path) for r in prov.fake.requests]
    assert ("graph.fake", "/v1.0/me/calendarView") in paths and ("gapi.fake", "/calendar/v3/calendars/primary/events") in paths
    q = dict(next(r for r in prov.fake.requests if r.url.path.endswith("/primary/events")
                  and "timeMax" in r.url.params).url.params)
    assert q["singleEvents"] == "true" and "timeMin" in q and "timeMax" in q


async def test_access_token_is_refreshed_before_expiry(prov):
    gid = await account(prov)
    n = len(prov.fake.forms)
    await prov.svc.calendars.sync(gid)
    assert len(prov.fake.forms) == n                              # still valid: no refresh
    prov.svc.db.execute("UPDATE calendar_accounts SET expires_at=? WHERE id=?", (iso(NOW + timedelta(seconds=30)), gid))
    await prov.svc.calendars.sync(gid)
    assert prov.fake.forms[-1]["grant_type"] == "refresh_token" and row(prov, gid)["status"] == "ok"


async def test_invalid_grant_is_reauth_and_stops_refreshing(prov):
    gid = await account(prov)
    prov.svc.db.execute("UPDATE calendar_accounts SET expires_at=? WHERE id=?", (iso(NOW - timedelta(hours=1)), gid))
    prov.fake.token_error = (400, {"error": "invalid_grant", "error_description": "RT-secret-1 expired"})
    await prov.svc.calendars.sync(gid)
    r = row(prov, gid)
    assert r["status"] == "reauth" and "RT-secret" not in r["last_error"]
    n = len(prov.fake.forms)
    await prov.svc.calendars.sync(gid)
    await prov.svc.calendars.sync(gid, force=True)
    assert len(prov.fake.forms) == n and row(prov, gid)["status"] == "reauth"
    assert prov.svc.calendars.start_sync(gid) is not None
    await prov.svc.calendars._tasks[gid]
    assert row(prov, gid)["status"] == "reauth"                  # Sync now does not clear it either
    prov.fake.token_error = None
    _, _, again = await sign_in(prov)                             # Sign in again
    assert again.status_code == 200 and row(prov, gid)["status"] in ("ok", "syncing")


async def test_backoff_15_30_60_then_reset(prov, monkeypatch):
    gid = await account(prov)
    prov.fake.api_status = 503
    waits = []
    for _ in range(4):
        await prov.svc.calendars.sync(gid, force=True)
        r = row(prov, gid)
        assert r["status"] == "error"
        waits.append(round((calendars.to_utc(r["retry_at"]) - datetime.now(timezone.utc)).total_seconds() / 60))
    assert waits == [15, 30, 60, 60]
    n = len(prov.fake.requests)
    await prov.svc.calendars.sync(gid)                            # the poll waits for retry_at
    assert len(prov.fake.requests) == n
    prov.fake.api_status = 200
    await prov.svc.calendars.sync(gid, force=True)
    r = row(prov, gid)
    assert (r["status"], r["fails"], r["retry_at"]) == ("ok", 0, None)


async def test_429_and_network_errors_are_errors_not_reauth(prov):
    gid = await account(prov)
    prov.fake.api_status = 429
    await prov.svc.calendars.sync(gid, force=True)
    assert row(prov, gid)["status"] == "error" and "429" in row(prov, gid)["last_error"]


async def test_tokens_never_in_logs_or_errors_during_sync(prov, caplog):
    caplog.set_level(logging.DEBUG)
    gid = await account(prov)
    prov.fake.api_status = 500
    await prov.svc.calendars.sync(gid, force=True)
    text = caplog.text + (row(prov, gid)["last_error"] or "") + (await prov.client.get("/api/calendars")).text
    assert not any(s in text for s in SECRETS)


# ---------------------------------------------------------------------------------------------- review fixes
async def test_flows_are_capped_and_the_oldest_goes(prov):
    first = None
    for _ in range(calendar_oauth.MAX_FLOWS + 5):
        r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
        first = first or r.json()["flow_id"]
    flows = prov.svc.calendars.oauth.flows
    assert len(flows) == calendar_oauth.MAX_FLOWS and first not in flows and r.json()["flow_id"] in flows


async def test_server_events_are_cleaned_and_the_url_must_be_http(prov):
    prov.fake.graph_items = [{"id": "m1", "subject": "Hi\x07 there\n" + "t" * 300, "attendees": [],
                              "onlineMeeting": {"joinUrl": "javascript:alert(1)"},
                              "start": {"dateTime": iso(NOW + timedelta(hours=2))[:-1] + ".0000000"},
                              "end": {"dateTime": iso(NOW + timedelta(hours=3))[:-1] + ".0000000"}}]
    mid = await account(prov, "microsoft")
    await prov.svc.calendars.sync(mid)
    e = calendars.events_between(prov.svc.db, NOW, NOW + timedelta(days=1))[0]
    assert "\x07" not in e["title"] and "\n" not in e["title"] and len(e["title"]) == 200
    assert e["conference_url"] is None


async def test_malformed_join_url_becomes_none_and_the_sync_survives(prov):
    def item(i, url):
        return {"id": i, "subject": i, "attendees": [], "onlineMeeting": {"joinUrl": url},
                "start": {"dateTime": iso(NOW + timedelta(hours=2))[:-1] + ".0000000"},
                "end": {"dateTime": iso(NOW + timedelta(hours=3))[:-1] + ".0000000"}}
    prov.fake.graph_items = [item("bad", "http://[x"), item("ok", "https://meet.example.com/x")]
    mid = await account(prov, "microsoft")
    await prov.svc.calendars.sync(mid)
    got = {e["uid"]: e["conference_url"] for e in calendars.events_between(prov.svc.db, NOW, NOW + timedelta(days=1))}
    assert got == {"bad": None, "ok": "https://meet.example.com/x"}


async def test_provider_answer_over_5_mb_is_an_error(prov):
    gid = await account(prov)
    prov.fake.google_items = [{**g_event("big"), "summary": "x" * ((5 << 20) + 1)}]
    await prov.svc.calendars.sync(gid, force=True)
    r = row(prov, gid)
    assert r["status"] == "error" and "5 MB" in r["last_error"]


async def test_sign_in_again_waits_for_a_running_sync(prov):
    import asyncio
    gid = await account(prov)
    async with prov.svc.calendars._locks.setdefault(gid, asyncio.Lock()):
        task = asyncio.create_task(sign_in(prov))
        await asyncio.sleep(0.1)
        assert not task.done()                                    # its token write queues behind the sync
    assert (await task)[2].status_code == 200
