"""The app-issued dashboard session: ticket verification, the cookie exchange, and the log redaction.

No GPU, no network. The ticket is minted here with an **independent** copy of the app's wire format
(`app/src/whisper_app/worker_dashboard.py`) rather than with the worker's own signer, so a drift on either side
of the HMAC label/encoding fails a test instead of locking the owner out of the dashboard in production.

Design: owner decision 2026-10-27, option 1 (app-issued dashboard session).
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import time
import unittest
from unittest.mock import patch

import server

TOKEN = "s3cret-token-0123456789"
TICKET_LABEL = b"whisper-asr:worker-dashboard-ticket:v1"


def app_ticket(secret, wid="01JROW", jti="jti-1", exp=None, ttl=60, now=None):
    """The app's ticket, implemented from the documented format (not from `server._sign`)."""
    exp = int((time.time() if now is None else now) + ttl) if exp is None else int(exp)
    payload = json.dumps({"v": 1, "wid": wid, "jti": jti, "exp": exp},
                         separators=(",", ":"), sort_keys=True).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    key = hmac.new(secret.encode(), TICKET_LABEL, hashlib.sha256).digest()
    sig = base64.urlsafe_b64encode(hmac.new(key, body.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{body}.{sig}"


class SessionCase(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(server, "WORKER_TOKEN", TOKEN)
        patcher.start()
        self.addCleanup(patcher.stop)
        with server._used_lock:
            server._used_tickets.clear()

    # ---------------------------------------------------------------- helpers
    async def request(self, method, path, query="", headers=None):
        """One real request through the ASGI app; returns (status, body, headers-by-name)."""
        status = {}
        body = bytearray()
        out = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                out.extend(message.get("headers") or [])
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
            "headers": [(b"host", b"worker")] + [(k.lower().encode("latin-1"), v.encode("latin-1"))
                                                 for k, v in (headers or {}).items()],
            "client": ("127.0.0.1", 4242),
            "server": ("worker", 9000), "app": server.app,
        }
        await server.app(scope, receive, send)
        return status.get("code"), bytes(body), out

    def exchange(self, ticket=None, headers=None, secret_ok=True):
        query = "" if ticket is None else f"ticket={ticket}"
        status, body, out = asyncio.run(self.request("GET", server.DASHBOARD_PATH, query, headers))
        return status, body, out

    def cookie_of(self, headers):
        for key, value in headers:
            if key == b"set-cookie":
                return value.decode()
        return ""

    def api_with_cookie(self, cookie, path="/api/stats"):
        headers = {"Cookie": f"{server.SESSION_COOKIE}={cookie}"} if cookie else None
        return asyncio.run(self.request("GET", path, headers=headers))


class TicketFormatTest(SessionCase):
    def test_a_ticket_minted_by_the_app_is_accepted_and_redirects_to_the_root(self):
        status, _body, headers = self.exchange(app_ticket(TOKEN))
        self.assertEqual(status, 302)
        self.assertEqual(dict((k, v) for k, v in headers if k in (b"location",))[b"location"], b"/")
        self.assertEqual(dict(headers).get(b"cache-control"), b"no-store")

    def test_the_cookie_is_httponly_lax_session_scoped_and_not_secure_over_http(self):
        _status, _body, headers = self.exchange(app_ticket(TOKEN))
        cookie = self.cookie_of(headers)
        self.assertTrue(cookie.startswith(f"{server.SESSION_COOKIE}="), cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=lax", cookie)
        self.assertIn("Path=/", cookie)
        self.assertIn(f"Max-Age={server.SESSION_TTL_S}", cookie)
        self.assertNotIn("Secure", cookie, "a Secure cookie would be dropped over plain http on the LAN")
        self.assertNotIn(TOKEN, cookie, "the session cookie must never carry the token")
        # 12 h, signed with its own label
        payload = server.verify_session(cookie.split("=", 1)[1].split(";", 1)[0])
        self.assertIsNotNone(payload)
        self.assertEqual(payload["wid"], "01JROW")
        self.assertGreater(payload["exp"], time.time() + server.SESSION_TTL_S - 60)

    def test_secure_is_set_when_the_browser_is_on_https(self):
        _status, _body, headers = self.exchange(app_ticket(TOKEN), headers={"X-Forwarded-Proto": "https"})
        self.assertIn("Secure", self.cookie_of(headers))

    def test_the_redirect_and_the_error_page_never_contain_the_ticket(self):
        ticket = app_ticket(TOKEN)
        _status, _body, headers = self.exchange(ticket)
        self.assertNotIn(ticket.encode(), b"".join(v for k, v in headers))
        used = app_ticket(TOKEN, jti="reused")
        self.exchange(used)
        status, body, _headers = self.exchange(used)
        self.assertEqual(status, 401)
        self.assertNotIn(used.encode(), body)
        self.assertIn(b"Open the app to start a new session.", body)


class TicketRejectionTest(SessionCase):
    def assert_refused(self, ticket=None, status_expect=401):
        status, body, headers = self.exchange(ticket)
        self.assertEqual(status, status_expect)
        self.assertEqual(self.cookie_of(headers), "", "a refused ticket must not hand out a session")
        self.assertIn(b"Open the app to start a new session.", body)
        self.assertIn(b"<!doctype html>", body)
        return body

    def test_a_ticket_works_exactly_once(self):
        ticket = app_ticket(TOKEN, jti="one-shot")
        self.assertEqual(self.exchange(ticket)[0], 302)
        status, body, _headers = self.exchange(ticket)         # a reload, a shared link, a prefetch
        self.assertEqual(status, 401)
        self.assertIn(b"expired or was already used", body)

    def test_an_expired_ticket_is_refused(self):
        self.assert_refused(app_ticket(TOKEN, exp=int(time.time()) - 1))

    def test_a_tampered_ticket_is_refused(self):
        ticket = app_ticket(TOKEN)
        body, _, sig = ticket.partition(".")
        forged = base64.urlsafe_b64encode(json.dumps(
            {"v": 1, "wid": "someone-else", "jti": "x", "exp": int(time.time()) + 60}).encode()
        ).decode().rstrip("=")
        self.assert_refused(f"{forged}.{sig}")
        self.assert_refused(f"{body}.{'A' * len(sig)}")

    def test_a_ticket_signed_for_another_worker_is_refused(self):
        """The key is this worker's own token, so another worker's app-signed ticket cannot be replayed here."""
        self.assert_refused(app_ticket("another-workers-token-value"))

    def test_a_missing_or_junk_ticket_is_refused(self):
        self.assert_refused(None)
        self.assert_refused("")
        self.assert_refused("not-a-ticket")
        self.assert_refused("a.b.c")
        self.assert_refused("x" * 5000)

    def test_a_ticket_cannot_be_replayed_as_a_session_cookie(self):
        """The two labels are separate keys: a ticket in the cookie is not a session."""
        ticket = app_ticket(TOKEN, jti="as-cookie")
        self.assertEqual(self.exchange(ticket)[0], 302)
        status, _body, _headers = self.api_with_cookie(ticket)
        self.assertEqual(status, 401)

    def test_an_expired_session_cookie_is_refused(self):
        status, _body, _headers = self.api_with_cookie(server.sign_session("01JROW", ttl=-1))
        self.assertEqual(status, 401)


class SessionCredentialTest(SessionCase):
    def session(self):
        ticket = app_ticket(TOKEN, jti="session-1")
        status, _body, headers = self.exchange(ticket)
        self.assertEqual(status, 302)
        return self.cookie_of(headers).split("=", 1)[1].split(";", 1)[0]

    def test_the_cookie_authenticates_the_api_and_is_reported_as_a_session(self):
        cookie = self.session()
        status, body, _headers = self.api_with_cookie(cookie)
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIs(payload["session"], True)
        self.assertEqual(self.api_with_cookie(cookie, "/api/system")[0], 200)
        self.assertEqual(self.api_with_cookie(cookie, "/api/jobs")[0], 200)

    def test_no_credential_is_still_401_and_a_token_request_is_not_a_session(self):
        self.assertEqual(self.api_with_cookie("")[0], 401)
        status, body, _headers = asyncio.run(self.request("GET", "/api/stats",
                                                          headers={"X-Worker-Token": TOKEN}))
        self.assertEqual(status, 200)
        self.assertIs(json.loads(body)["session"], False)

    def test_the_token_paths_keep_working_unchanged(self):
        for headers in ({"X-Worker-Token": TOKEN}, {"Authorization": f"Bearer {TOKEN}"}):
            self.assertEqual(asyncio.run(self.request("GET", "/health", headers=headers))[0], 200)

    def test_the_dashboard_shell_stays_public(self):
        self.assertEqual(asyncio.run(self.request("GET", "/"))[0], 200)
        self.assertTrue(server._is_public_path("/dashboard"))
        self.assertTrue(server._is_public_path("/dashboard/logout"))   # only ever deletes a cookie
        for path in ("/dashboard/", "/dashboard/x", "/dashboard/logout/x", "/api/stats"):
            self.assertFalse(server._is_public_path(path), path)

    def test_without_a_token_the_exchange_needs_no_session(self):
        """The old unauthenticated worker: there is no secret to sign with, and the API is already open."""
        with patch.object(server, "WORKER_TOKEN", ""):
            status, _body, headers = self.exchange()
            self.assertEqual(status, 302)
            self.assertEqual(self.cookie_of(headers), "")
            self.assertEqual(asyncio.run(self.request("GET", "/api/stats"))[0], 200)


class CookieIsNotAmbientTest(SessionCase):
    """W1: a session cookie is ambient, so a write it authenticates must also prove it is same-origin.

    `SameSite=Lax` stops a cross-*site* request, but another port on this host is the same site — an HTML form
    there could submit a bodyless POST (`/text/unload`, `/download/cancel`, …) with the cookie attached.
    """

    def login(self):
        status, _body, headers = self.exchange(app_ticket(TOKEN, jti="w1-session"))
        self.assertEqual(status, 302)
        return self.cookie_of(headers).split("=", 1)[1].split(";", 1)[0]

    def post(self, cookie, path="/text/unload", **evidence):
        headers = dict(evidence)
        if cookie:
            headers["Cookie"] = f"{server.SESSION_COOKIE}={cookie}"
        return asyncio.run(self.request("POST", path, headers=headers))

    def test_a_same_origin_write_from_the_dashboard_is_allowed(self):
        cookie = self.login()
        for evidence in ({"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://worker"}):
            status, _body, _headers = self.post(cookie, **evidence)
            self.assertEqual(status, 200, evidence)     # /text/unload with nothing loaded is a cheap 200

    def test_a_cross_site_same_site_or_evidence_less_write_is_refused(self):
        cookie = self.login()
        for evidence in ({"Sec-Fetch-Site": "cross-site"},
                         {"Sec-Fetch-Site": "same-site"},           # another port on this host: same site
                         {"Origin": "http://evil.example:9000"},
                         {}):                                       # no browser evidence at all
            status, body, headers = self.post(cookie, **evidence)
            self.assertEqual(status, 403, evidence)
            self.assertIn(b"cross-origin", body)
            self.assertEqual(dict(headers).get(b"cache-control"), b"no-store", evidence)

    def test_a_token_write_needs_no_origin_evidence(self):
        """No browser attaches the token header on its own, so the token forms stay as they were."""
        for headers in ({"X-Worker-Token": TOKEN}, {"Authorization": f"Bearer {TOKEN}"}):
            self.assertEqual(asyncio.run(self.request("POST", "/text/unload", headers=headers))[0], 200)
        # a cross-site POST with no cookie is simply unauthenticated, not a cross-origin refusal
        self.assertEqual(self.post("", **{"Sec-Fetch-Site": "cross-site"})[0], 401)

    def test_reads_are_untouched(self):
        self.assertEqual(self.api_with_cookie(self.login())[0], 200)


class SignOutTest(SessionCase):
    def login(self):
        status, _body, headers = self.exchange(app_ticket(TOKEN, jti="w2-session"))
        self.assertEqual(status, 302)
        return self.cookie_of(headers).split("=", 1)[1].split(";", 1)[0]

    def logout(self, headers=None):
        return asyncio.run(self.request("POST", server.LOGOUT_PATH, headers=headers))

    def test_signing_out_clears_the_cookie_and_is_uncacheable(self):
        cookie = self.login()
        status, _body, headers = self.logout({"Cookie": f"{server.SESSION_COOKIE}={cookie}",
                                              "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 302)
        self.assertEqual(dict(headers)[b"location"], b"/")
        cleared = self.cookie_of(headers)
        self.assertTrue(cleared.startswith(f"{server.SESSION_COOKIE}="), cleared)
        self.assertIn("Path=/", cleared)
        self.assertIn("Max-Age=0", cleared)
        self.assertEqual(dict(headers).get(b"cache-control"), b"no-store")

    def test_an_expired_session_can_still_be_signed_out(self):
        """No cookie at all, and a cookie that no longer verifies: both clear it rather than 401."""
        self.assertEqual(self.logout()[0], 302)
        expired = server.sign_session("01JROW", ttl=-1)
        self.assertEqual(self.logout({"Cookie": f"{server.SESSION_COOKIE}={expired}",
                                      "Origin": "http://worker"})[0], 302)

    def test_a_cross_site_form_cannot_sign_the_owner_out(self):
        cookie = self.login()
        status, body, headers = self.logout({"Cookie": f"{server.SESSION_COOKIE}={cookie}",
                                             "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(status, 403)
        self.assertEqual(self.cookie_of(headers), "", "a refused sign-out must not clear the cookie")
        self.assertIn(b"cross-origin", body)


class AccessLogTest(unittest.TestCase):
    @staticmethod
    def record(method, path, status=200, args=None):
        return logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
            args if args is not None else ("127.0.0.1:5000", method, path, "1.1", status), None,
        )

    def test_the_ticket_query_never_reaches_the_log(self):
        flt = server._RedactTickets()
        ticket = "eyJ2IjoxfQ.c2ln"
        rec = self.record("GET", f"/dashboard?ticket={ticket}")
        self.assertTrue(flt.filter(rec))                     # the line is kept: a failed exchange is worth seeing
        line = rec.getMessage()
        self.assertNotIn(ticket, line)
        self.assertNotIn("ticket=", line)
        self.assertIn("GET /dashboard HTTP/1.1", line)

    def test_other_paths_are_untouched(self):
        flt = server._RedactTickets()
        for path in ("/api/stats?limit=1", "/health", "/dashboardish?x=1", "/"):
            rec = self.record("GET", path)
            before = self.record("GET", path).args
            flt.filter(rec)
            self.assertEqual(rec.args, before, path)

    def test_a_changed_args_shape_is_kept_not_raised(self):
        flt = server._RedactTickets()
        rec = self.record("GET", "/dashboard", args=("only-one",))
        self.assertTrue(flt.filter(rec))
        self.assertEqual(rec.args, ("only-one",))

    def test_installing_the_filters_is_idempotent(self):
        access = logging.getLogger("uvicorn.access")
        before = list(access.filters)
        self.addCleanup(lambda: [access.removeFilter(f) for f in access.filters if f not in before])
        server._quiet_poll_logs()
        server._quiet_poll_logs()
        for kind in (server._QuietPolls, server._RedactTickets):
            self.assertEqual(len([f for f in access.filters if isinstance(f, kind)]), 1, kind.__name__)

    def test_the_filters_are_attached_by_import_not_by_main(self):
        """`uvicorn server:app` never runs `__main__`: redaction must not depend on the launch path.

        Nothing in this test installs the filters — they are here only because importing the module does it —
        and the attached `_RedactTickets` really strips the ticket from a line uvicorn would format.
        """
        access = logging.getLogger("uvicorn.access")
        for kind in (server._QuietPolls, server._RedactTickets):
            self.assertEqual(len([f for f in access.filters if isinstance(f, kind)]), 1, kind.__name__)
        ticket = "eyJ2IjoxfQ.c2ln"
        rec = self.record("GET", f"/dashboard?ticket={ticket}")
        for flt in access.filters:
            flt.filter(rec)
        self.assertNotIn(ticket, rec.getMessage())
        self.assertNotIn("ticket=", rec.getMessage())
        self.assertIn("GET /dashboard HTTP/1.1", rec.getMessage())


if __name__ == "__main__":
    unittest.main()
