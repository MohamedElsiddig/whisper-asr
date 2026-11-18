"""P9.2 B1+B2: connectors, the note send, the `note_templates` setting. Only httpx.MockTransport fakes: no real token,
no network (docs/API-CONTRACT.md "P9.2 — Connectors and templates")."""
import json
import logging
import pathlib
import re

import httpx
import pytest

from whisper_app import connectors as cmod

HOOK = "https://hooks.slack.com/services/T000/B000/abcdWXYZ1234"
LINEAR_KEY = "lin_api_FAKEKEY0123456789"
GH_KEY = "github_pat_FAKE0123456789"


@pytest.fixture
async def h(make_harness):
    return await make_harness()


class Fake:
    """A transport that records every request and answers by `handler(request)`."""

    def __init__(self, handler):
        self.calls, self.handler = [], handler
        self.transport = httpx.MockTransport(self._go)

    def _go(self, request):
        self.calls.append(request)
        return self.handler(request)


def use(h, handler):
    f = Fake(handler)
    h.app.state.services.connectors.transport = f.transport
    return f


async def make(h, kind="slack_webhook", secret=HOOK, **kw):
    r = await h.client.post("/api/connectors", json={"kind": kind, "secret": secret, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def note(h):
    return (await h.client.post("/api/notes", json={"title": "T", "body": "b"})).json()["id"]


def gh_ok(request):
    assert request.url.host == "api.github.com"
    return httpx.Response(201, json={"html_url": "https://github.com/o/r/issues/%d" % len(request.content)})


# ---------------------------------------------------------------- storage
async def test_secret_never_returned_hint_only_and_patch_keeps(h):
    c = await make(h, label="  Team  ")
    assert c["label"] == "Team" and c["has_secret"] and c["secret_hint"] == "••••1234" and "secret" not in c
    assert HOOK not in (await h.client.get("/api/connectors")).text
    p = (await h.client.patch(f"/api/connectors/{c['id']}", json={"label": "Ops"})).json()
    assert p["label"] == "Ops" and p["secret_hint"] == "••••1234"                 # no secret in the PATCH: kept
    p = (await h.client.patch(f"/api/connectors/{c['id']}",
                              json={"secret": HOOK[:-4] + "9999"})).json()
    assert p["secret_hint"] == "••••9999" and HOOK not in json.dumps(p)


@pytest.mark.parametrize("kind,secret", [("slack_webhook", "http://hooks.slack.com/services/T0/B0/xxxxxxxxxx"),
                                         ("slack_webhook", "https://evil.example/services/T0/B0/xxxxxxxxxx"),
                                         ("slack_webhook", "https://hooks.slack.com.evil.example/services/T0/B0/xxxxxxxx"),
                                         ("slack_bot", "xoxb-0000-fake-token-1234"), ("linear", "short"),
                                         ("github", "ghp bad token 12345"), ("nope", "xxxxxxxxxxxx")])
async def test_bad_secret_or_kind_422(h, kind, secret):
    r = await h.client.post("/api/connectors", json={"kind": kind, "secret": secret})
    assert r.status_code == 422 and r.json()["code"] == "invalid"


async def test_config_validation_and_repo_cap(h):
    ok = await make(h, "github", GH_KEY, config={"repos": ["o/r", "o/r", "o/s"]})
    assert ok["config"] == {"repos": ["o/r", "o/s"]}
    for bad in ({"repos": ["no-slash"]}, {"repos": "o/r"}, {"team_id": "x"}):
        r = await h.client.patch(f"/api/connectors/{ok['id']}", json={"config": bad})
        assert r.status_code == 422, bad
    r = await h.client.patch(f"/api/connectors/{ok['id']}", json={"config": {"repos": [f"o/r{i}" for i in range(11)]}})
    assert r.status_code == 422 and r.json()["code"] == "too_long"


async def test_unknown_connector_and_delete_keeps_send_log(h):
    use(h, lambda r: httpx.Response(200, text="ok"))
    for call in (h.client.patch("/api/connectors/zzz", json={}), h.client.delete("/api/connectors/zzz"),
                 h.client.post("/api/connectors/zzz/test"), h.client.get("/api/connectors/zzz/targets")):
        r = await call
        assert r.status_code == 404 and r.json()["code"] == "connector_not_found"
    c, nid = await make(h, label="Ops"), await note(h)
    await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "hi"})
    assert (await h.client.delete(f"/api/connectors/{c['id']}")).status_code == 204
    assert (await h.client.get(f"/api/notes/{nid}")).json()["sends"][0]["connector_label"] == "Ops"


# ---------------------------------------------------------------- egress
async def test_slack_webhook_send_shape_and_redirect_not_followed(h):
    f = use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "Hello"})
    assert r.status_code == 200 and r.json() == {"status": "sent", "urls": [], "failed": []}
    assert len(f.calls) == 1 and str(f.calls[0].url) == HOOK and json.loads(f.calls[0].content) == {"text": "Hello"}
    f = use(h, lambda r: httpx.Response(302, headers={"location": "https://evil.example/x"}))
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0002", "message": "Hello"})
    assert r.status_code == 502 and r.json()["code"] == "send_failed" and len(f.calls) == 1        # not followed


async def test_egress_hosts_are_fixed(h):
    svc = h.app.state.services.connectors
    f = use(h, lambda r: httpx.Response(200))
    for url in ("https://evil.example/x", "http://hooks.slack.com/services/x", "https://api.github.com.evil.example/"):
        with pytest.raises(cmod.NoteError) as e:
            await svc._call("GET", url)
        assert e.value.code == "egress_refused"
    assert not f.calls
    assert set(cmod.ALLOWED_HOSTS) == {"hooks.slack.com", "api.linear.app", "api.github.com"}


async def test_proxy_env_ignored(h, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")       # a proxy would fail here: the fake transport must be used
    f = use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"})
    assert r.status_code == 200 and len(f.calls) == 1


@pytest.mark.parametrize("status,code", [(401, "secret_rejected"), (403, "secret_rejected"), (429, "send_failed"),
                                         (500, "send_failed")])
async def test_github_status_mapping(h, status, code):
    use(h, lambda r: httpx.Response(status, json={"message": "x"}))
    c, nid = await make(h, "github", GH_KEY, config={"repos": ["o/r"]}), await note(h)
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "target": "o/r",
                                                           "issues": [{"title": "t", "body": "b"}]})
    assert r.status_code == 502 and r.json()["code"] == code
    assert (await h.client.get(f"/api/notes/{nid}")).json()["sends"] == []        # a failed send leaves no log row


# ---------------------------------------------------------------- the send: GitHub / Linear / Slack bot
async def test_github_label_config_and_labels_in_request(h):
    c = await make(h, "github", GH_KEY, config={"repos": ["o/r"], "label": "  from-notes "})
    assert c["config"] == {"repos": ["o/r"], "label": "from-notes"}
    for bad in ("a,b", "a\nb", 5, "x" * 51):
        r = await h.client.patch(f"/api/connectors/{c['id']}", json={"config": {"label": bad}})
        assert r.status_code == 422 and r.json()["code"] == "invalid", bad
    r = await h.client.post("/api/connectors", json={"kind": "slack_webhook", "secret": HOOK, "config": {"label": "x"}})
    assert r.status_code == 422
    bodies = []
    use(h, lambda q: (bodies.append(json.loads(q.content)), gh_ok(q))[1])
    nid = await note(h)
    send = {"connector_id": c["id"], "target": "o/r", "issues": [{"title": "t", "body": "b"}]}
    assert (await h.client.post(f"/api/notes/{nid}/send", json={**send, "client_send_id": "send-0001"})).status_code == 200
    r = await h.client.patch(f"/api/connectors/{c['id']}", json={"config": {"repos": ["o/r"], "label": ""}})
    assert r.json()["config"] == {"repos": ["o/r"]}
    assert (await h.client.post(f"/api/notes/{nid}/send", json={**send, "client_send_id": "send-0002"})).status_code == 200
    assert bodies[0]["labels"] == ["from-notes"] and "labels" not in bodies[1]


async def test_github_issues_shape_allowlist_and_partial(h):
    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 2:
            return httpx.Response(422, json={"message": "no"})
        return httpx.Response(201, json={"html_url": "https://github.com/o/r/issues/1"})

    use(h, handler)
    c, nid = await make(h, "github", GH_KEY, config={"repos": ["o/r"]}), await note(h)
    base = {"connector_id": c["id"], "target": "o/r", "client_send_id": "send-0001"}
    out = await h.client.post(f"/api/notes/{nid}/send", json={**base, "target": "o/other", "issues": [{"title": "t", "body": ""}]})
    assert out.status_code == 422 and out.json()["code"] == "target_not_allowed" and not seen
    issues = [{"title": f"t{i}", "body": f"b{i}"} for i in range(3)]
    r = await h.client.post(f"/api/notes/{nid}/send", json={**base, "issues": issues})
    assert r.status_code == 200 and r.json()["status"] == "partial"
    assert r.json()["urls"] == ["https://github.com/o/r/issues/1"]
    assert r.json()["failed"] == [{"index": 1, "code": "send_failed"}, {"index": 2, "code": "not_attempted"}]
    assert len(seen) == 2                                                          # stopped at the first failure
    q = seen[0]
    assert str(q.url) == "https://api.github.com/repos/o/r/issues" and q.headers["authorization"] == f"Bearer {GH_KEY}"
    assert json.loads(q.content) == {"title": "t0", "body": "b0"}
    sends = (await h.client.get(f"/api/notes/{nid}")).json()["sends"]
    assert sends[0]["status"] == "partial" and sends[0]["count"] == 3 and "b0" not in json.dumps(sends)
    assert sends[0] | {"at": 0} == {"connector_label": c["label"], "connector_kind": "github", "target": "o/r", "kind": "issues",
                                    "what": None, "count": 3, "failed": 2, "status": "partial",
                                    "urls": ["https://github.com/o/r/issues/1"], "at": 0}


async def test_linear_send_and_graphql_errors(h):
    answers = [{"data": {"issueCreate": {"success": True, "issue": {"identifier": "ENG-1", "url": "https://linear.app/x/issue/ENG-1"}}}},
               {"errors": [{"message": "Authentication required"}]}, {"errors": [{"message": "boom"}]}]
    f = use(h, lambda r: httpx.Response(200, json=answers.pop(0)))
    c, nid = await make(h, "linear", LINEAR_KEY, config={"team_id": "team-1"}), await note(h)
    base = {"connector_id": c["id"], "target": "team-1", "issues": [{"title": "T", "body": "B"}]}
    r = await h.client.post(f"/api/notes/{nid}/send", json={**base, "client_send_id": "send-0001"})
    assert r.json() == {"status": "sent", "urls": ["https://linear.app/x/issue/ENG-1"], "failed": []}
    q = f.calls[0]
    assert str(q.url) == "https://api.linear.app/graphql" and q.headers["authorization"] == LINEAR_KEY
    assert json.loads(q.content)["variables"]["i"] == {"teamId": "team-1", "title": "T", "description": "B"}
    r = await h.client.post(f"/api/notes/{nid}/send", json={**base, "client_send_id": "send-0002"})
    assert r.status_code == 502 and r.json()["code"] == "secret_rejected"
    r = await h.client.post(f"/api/notes/{nid}/send", json={**base, "client_send_id": "send-0003"})
    assert r.status_code == 502 and r.json()["code"] == "send_failed"
    r = await h.client.post(f"/api/notes/{nid}/send", json={**base, "target": "other", "client_send_id": "send-0004"})
    assert r.status_code == 422 and r.json()["code"] == "target_not_allowed"


async def test_stale_sending_row_is_dropped_but_a_fresh_one_blocks(h):
    f = use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    body = {"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"}
    ins = ("INSERT INTO note_sends(id, note_id, connector_id, connector_label, connector_kind, kind, target, count, status,"
           " client_send_id, created_at) VALUES('s1',?,?,'L','slack_webhook','message','',1,'sending','send-0001',?)")
    svc = h.app.state.services.connectors
    svc.db.execute(ins, (nid, c["id"], cmod.now_iso()))
    r = await h.client.post(f"/api/notes/{nid}/send", json=body)
    assert r.status_code == 409 and r.json()["code"] == "send_in_progress" and not f.calls
    svc.db.execute("UPDATE note_sends SET created_at='2020-01-01T00:00:00.000Z'")
    assert (await h.client.post(f"/api/notes/{nid}/send", json=body)).status_code == 200 and len(f.calls) == 1


async def test_bad_repo_and_client_id_anchors_422(h):
    c = await make(h, "github", GH_KEY, config={"repos": ["o/r"]})
    for bad in ("o/r\n", "../..", "./x", "o/.."):
        r = await h.client.patch(f"/api/connectors/{c['id']}", json={"config": {"repos": [bad]}})
        assert r.status_code == 422, bad
    nid = await note(h)
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001\n", "message": "x"})
    assert r.status_code == 422


async def test_update_clears_last_test_on_secret_or_config_change(h):
    use(h, lambda r: httpx.Response(400, text="no_text"))
    c = await make(h)
    cid = c["id"]
    assert (await h.client.post(f"/api/connectors/{cid}/test")).json()["ok"] is True
    p = (await h.client.patch(f"/api/connectors/{cid}", json={"label": "Ops"})).json()
    assert p["last_test"] is not None                                   # a label change keeps it
    p = (await h.client.patch(f"/api/connectors/{cid}", json={"secret": HOOK[:-4] + "9999"})).json()
    assert p["last_test"] is None


# ---------------------------------------------------------------- idempotency and validation
async def test_client_send_id_is_idempotent(h):
    f = use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    body = {"connector_id": c["id"], "client_send_id": "send-0001", "message": "once"}
    a = await h.client.post(f"/api/notes/{nid}/send", json=body)
    b = await h.client.post(f"/api/notes/{nid}/send", json=body)
    assert a.json() == b.json() and len(f.calls) == 1
    other = await note(h)
    r = await h.client.post(f"/api/notes/{other}/send", json=body)
    assert r.status_code == 409 and r.json()["code"] == "send_id_reused" and len(f.calls) == 1


async def test_failed_send_may_retry_with_the_same_id(h):
    answers = [httpx.Response(500), httpx.Response(200, text="ok")]
    f = use(h, lambda r: answers.pop(0))
    c, nid = await make(h), await note(h)
    body = {"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"}
    assert (await h.client.post(f"/api/notes/{nid}/send", json=body)).status_code == 502
    assert (await h.client.post(f"/api/notes/{nid}/send", json=body)).status_code == 200 and len(f.calls) == 2


async def test_send_validation_and_errors(h):
    f = use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    base = {"connector_id": c["id"], "client_send_id": "send-0001"}

    async def post(note_id=nid, **kw):
        return await h.client.post(f"/api/notes/{note_id}/send", json={**base, **kw})

    assert (await post(message="x" * 4001)).json()["code"] == "too_long"
    assert (await post(message="  ")).json()["code"] == "invalid"
    assert (await post(message="x", issues=[{"title": "t", "body": ""}])).status_code == 422       # both
    assert (await post(message="x", client_send_id="bad id!")).status_code == 422
    assert (await post(message="x", extra=1)).status_code == 422
    assert (await post(note_id="nope", message="x")).json()["code"] == "note_not_found"
    assert (await post(message="x", connector_id="nope")).json()["code"] == "connector_not_found"
    g = await make(h, "github", GH_KEY, config={"repos": ["o/r"]})
    big = {"connector_id": g["id"], "target": "o/r"}
    assert (await post(**big, issues=[{"title": "t", "body": ""}] * 21)).json()["code"] == "too_long"
    assert (await post(**big, issues=[{"title": "t" * 257, "body": ""}])).json()["code"] == "too_long"
    assert (await post(**big, issues=[{"title": " ", "body": ""}])).json()["code"] == "invalid"
    assert (await post(**big, message="x")).status_code == 422                                      # a message to GitHub
    await h.client.patch(f"/api/connectors/{c['id']}", json={"enabled": False})
    assert (await post(message="x")).json()["code"] == "connector_off"
    await h.client.delete(f"/api/notes/{nid}")
    await h.client.patch(f"/api/connectors/{c['id']}", json={"enabled": True})
    r = await post(message="x")
    assert r.status_code == 409 and r.json()["code"] == "note_in_trash" and not f.calls


async def test_send_what_and_items(h):
    use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)

    async def post(sid, **kw):
        return await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": sid, **kw})

    for bad in ({"what": "text"}, {"items": 0}, {"items": 101}, {"items": "3"}, {"items": 1.5}):
        r = await post("send-bad1", message="x", **bad)
        assert r.status_code == 422 and r.json()["code"] == "invalid", bad
    g = await make(h, "github", GH_KEY, config={"repos": ["o/r"]})
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": g["id"], "target": "o/r", "client_send_id": "send-bad2",
                                                            "issues": [{"title": "t", "body": ""}], "items": 2})
    assert r.status_code == 422 and r.json()["code"] == "invalid"
    assert (await post("send-0001", message="x", what="summary", items=4)).status_code == 200
    assert (await post("send-0002", message="x")).status_code == 200
    s = (await h.client.get(f"/api/notes/{nid}")).json()["sends"]
    assert [(x["connector_kind"], x["what"], x["count"], x["failed"], x["target"]) for x in s] == [
        ("slack_webhook", None, 1, 0, ""), ("slack_webhook", "summary", 4, 0, "")]


async def test_note_delete_cascades_sends(h):
    use(h, lambda r: httpx.Response(200, text="ok"))
    c, nid = await make(h), await note(h)
    await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"})
    assert h.app.state.services.db.one("SELECT COUNT(*) AS n FROM note_sends")["n"] == 1
    await h.client.delete(f"/api/notes/{nid}?forever=1")
    assert h.app.state.services.db.one("SELECT COUNT(*) AS n FROM note_sends")["n"] == 0


# ---------------------------------------------------------------- test button + rate limit
async def test_test_webhook_no_text_and_rejected(h):
    answers = [httpx.Response(400, text="no_text"), httpx.Response(404, text="no_service"), httpx.Response(200, text="ok")]
    f = use(h, lambda r: answers.pop(0))
    c = await make(h)
    assert (await h.client.post(f"/api/connectors/{c['id']}/test")).json() == {"ok": True, "error": None}
    assert json.loads(f.calls[0].content) == {}                                    # nothing to post
    assert (await h.client.post(f"/api/connectors/{c['id']}/test")).json() == {"ok": False, "error": "secret_rejected"}
    assert (await h.client.post(f"/api/connectors/{c['id']}/test")).json()["error"] == "send_failed"   # an unexpected 200
    lt = (await h.client.get("/api/connectors")).json()[0]["last_test"]
    assert lt["ok"] is False and lt["error"] == "send_failed"


async def test_test_github_and_linear_and_rate_limit(h):
    def handler(request):
        if request.url.host == "api.linear.app":
            return httpx.Response(200, json={"data": {"viewer": {"id": "u", "teams": {"nodes": [{"id": "t1", "key": "ENG", "name": "Eng"}]}}, "teams": {"nodes": [{"id": "t1", "key": "ENG", "name": "Eng"}]}}})
        return httpx.Response(200, json={"has_issues": request.url.path.endswith("/o/r")})

    f = use(h, handler)
    g = await make(h, "github", GH_KEY, config={"repos": ["o/r"]})
    assert (await h.client.post(f"/api/connectors/{g['id']}/test")).json()["ok"] is True
    await h.client.patch(f"/api/connectors/{g['id']}", json={"config": {"repos": ["o/r", "o/off"]}})
    assert (await h.client.post(f"/api/connectors/{g['id']}/test")).json() == {"ok": False, "error": "send_failed"}
    assert (await h.client.get(f"/api/connectors/{g['id']}/targets")).json()[0] == {"id": "o/r", "name": "o/r"}
    ln = await make(h, "linear", LINEAR_KEY)
    assert (await h.client.get(f"/api/connectors/{ln['id']}/targets")).json() == [{"id": "t1", "name": "ENG Eng"}]
    for _ in range(10):
        r = await h.client.post(f"/api/connectors/{ln['id']}/test")
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert f.calls


# ---------------------------------------------------------------- guards
async def test_cross_origin_writes_refused(h):
    c, nid = await make(h), await note(h)
    evil = {"origin": "https://evil.example"}
    for call in (h.client.post("/api/connectors", json={"kind": "linear", "secret": LINEAR_KEY}, headers=evil),
                 h.client.patch(f"/api/connectors/{c['id']}", json={}, headers=evil),
                 h.client.delete(f"/api/connectors/{c['id']}", headers=evil),
                 h.client.post(f"/api/connectors/{c['id']}/test", headers=evil),
                 h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"}, headers=evil)):
        r = await call
        assert r.status_code == 403 and r.json()["code"] == "cross_origin"
    assert len((await h.client.get("/api/connectors")).json()) == 1


async def test_access_password_and_no_api_key_reach_send(h):
    svc = h.app.state.services
    c, nid = await make(h), await note(h)
    _, key = svc.api_keys.create("everything", ["v1", "mcp", "lm_proxy"])
    svc.auth.set_password("correct horse battery")
    lan = httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)), base_url="http://192.168.1.50:9000")
    body = {"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"}
    async with lan:
        for hdr in ({}, {"authorization": f"Bearer {key}"}):
            assert (await lan.post(f"/api/notes/{nid}/send", json=body, headers=hdr)).status_code == 401
            assert (await lan.get("/api/connectors", headers=hdr)).status_code == 401
            assert (await lan.post("/api/connectors", json={"kind": "linear", "secret": LINEAR_KEY}, headers=hdr)).status_code == 401
        use(h, lambda r: httpx.Response(200, text="ok"))
        ok = await lan.post(f"/api/notes/{nid}/send", json=body, headers={"authorization": "Bearer correct horse battery"})
        assert ok.status_code == 200


def test_send_path_is_unreachable_from_assistant_mcp_v1_and_schedulers():
    """Only the routes (connectors_api), the service wiring (services) and the router list (main) name the module."""
    src = pathlib.Path(cmod.__file__).parent
    users = {f.name for f in src.rglob("*.py")
             if re.search(r"(from \.connectors|import connectors|\.connectors\b|connectors_api)", f.read_text())}
    assert users - {"connectors.py"} == {"connectors_api.py", "main.py", "services.py"}
    for f in ("assistant.py", "assistant_api.py", "assistant_intents.py", "mcp_tools.py", "openai_api.py", "notes_ai.py", "retention.py"):
        assert "connectors" not in (src / f).read_text(), f
    # the one route that sends is not under /v1 or /mcp, so no wak_ scope can match it
    from whisper_app.auth import scope_for_path
    assert scope_for_path("/api/notes/x/send") is None and scope_for_path("/api/connectors") is None


async def test_secrets_never_logged(h, caplog):
    caplog.set_level(logging.DEBUG)
    use(h, lambda r: httpx.Response(500, text=HOOK))
    c, nid = await make(h), await note(h)
    await h.client.post(f"/api/connectors/{c['id']}/test")
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "SECRET MEETING TEXT"})
    assert HOOK not in r.text and "abcdWXYZ1234" not in caplog.text and "SECRET MEETING TEXT" not in caplog.text


async def test_transport_error_does_not_leak_the_url(h):
    def boom(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    use(h, boom)
    c, nid = await make(h), await note(h)
    r = await h.client.post(f"/api/notes/{nid}/send", json={"connector_id": c["id"], "client_send_id": "send-0001", "message": "x"})
    assert r.status_code == 502 and "abcdWXYZ1234" not in r.text


# ---------------------------------------------------------------- templates setting
async def test_templates_seeded_and_validated(h):
    t = (await h.client.get("/api/settings")).json()["note_templates"]
    assert [x["name"] for x in t] == ["1:1", "Standup", "Interview", "Meeting"] and "## My to-dos" in t[0]["body"]
    mine = [{"id": "a", "name": "Mine", "body": "## X\n"}]
    assert (await h.client.put("/api/settings", json={"note_templates": mine})).json()["note_templates"] == mine
    assert (await h.client.put("/api/settings", json={"note_templates": []})).json()["note_templates"] == []
    bad = [{"note_templates": None}, {"note_templates": [{"id": "a", "name": "", "body": ""}]},
           {"note_templates": [{"id": "a", "name": "   ", "body": ""}]},
           {"note_templates": [{"id": "a", "name": "n" * 61, "body": ""}]},
           {"note_templates": [{"id": "a", "name": "n", "body": "x" * 5001}]},
           {"note_templates": [{"id": "bad id", "name": "n", "body": ""}]},
           {"note_templates": [{"id": "a", "name": "n", "body": "", "x": 1}]},
           {"note_templates": [{"id": "a", "name": "n", "body": ""}, {"id": "a", "name": "m", "body": ""}]},
           {"note_templates": [{"id": f"i{i}", "name": "n", "body": ""} for i in range(21)]}]
    for b in bad:
        assert (await h.client.put("/api/settings", json=b)).status_code == 422, b
    assert (await h.client.get("/api/settings")).json()["note_templates"] == []


async def test_templates_never_auto_inserted(h):
    n = (await h.client.post("/api/notes", json={"title": "x"})).json()
    assert (await h.client.get(f"/api/notes/{n['id']}")).json()["body"] == ""


async def test_at_most_20_connectors(h):
    """QA add: the documented cap (contract: 422 `too_many`)."""
    for _ in range(20):
        await make(h, kind="linear", secret=LINEAR_KEY)
    r = await h.client.post("/api/connectors", json={"kind": "linear", "secret": LINEAR_KEY})
    assert r.status_code == 422 and r.json()["code"] == "too_many"
