#!/usr/bin/env python3
"""The pin check on a real TLS socket: two throwaway self-signed certificates (openssl, made here, never kept), a local
HTTPS server that records every byte it receives after the handshake. Proves the item 6 rule end to end: an untrusted
or changed certificate means NOTHING is sent (no audio, no code, no password), and a pinned one works with urllib — the
same opener `dictate_core` uses once `tls.install()` ran."""
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _paths  # noqa: E402,F401

import dictate_core as core  # noqa: E402
from dictate_gtk4 import pairing, tls  # noqa: E402

OPENSSL = shutil.which("openssl")


def make_cert(directory: str, name: str) -> tuple[str, str]:
    key, crt = os.path.join(directory, f"{name}.key"), os.path.join(directory, f"{name}.crt")
    subprocess.run([OPENSSL, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", key, "-out", crt, "-days", "2", "-subj", f"/CN={name}.test.invalid",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                   check=True, capture_output=True)
    return crt, key


class Server:
    def __init__(self, crt: str, key: str):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(crt, key)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.received = []
        self.status = "200 OK"
        self.body = b"{}"
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def use(self, crt, key):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(crt, key)
        self.context = context

    def _serve(self):
        while not self._stop:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(raw,), daemon=True).start()

    def _one(self, raw):
        try:
            conn = self.context.wrap_socket(raw, server_side=True)
        except (ssl.SSLError, OSError):
            raw.close()
            return
        conn.settimeout(2)
        data = b""
        try:
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            head, _sep, body = data.partition(b"\r\n\r\n")
            length = 0
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1])
            while len(body) < length:              # read the whole body: closing on unread bytes resets the client
                chunk = conn.recv(65536)
                if not chunk:
                    break
                body += chunk
                data += chunk
        except (OSError, socket.timeout, ValueError):
            pass
        self.received.append(data)
        if data:
            head = f"HTTP/1.1 {self.status}\r\nContent-Type: application/json\r\nContent-Length: {len(self.body)}" \
                   "\r\nConnection: close\r\n\r\n"
            try:
                conn.sendall(head.encode() + self.body)
            except OSError:
                pass
        conn.close()

    def close(self):
        self._stop = True
        self.sock.close()

    def bytes_received(self) -> int:
        return sum(len(d) for d in self.received)


@unittest.skipUnless(OPENSSL, "openssl is not installed")
class PinnedConnections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="wd4-tls-")
        cls.one = make_cert(cls.dir, "one")
        cls.two = make_cert(cls.dir, "two")
        with open(cls.one[0], encoding="ascii") as handle:
            cls.fp_one = tls.parse_certificate(ssl.PEM_cert_to_DER_cert(handle.read())).fingerprint

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        self.server = Server(*self.one)
        self.url = f"https://127.0.0.1:{self.server.port}"
        self.origin = self.url
        self.trust = tls.TrustStore()
        self.opener = tls.build_opener(self.trust)

    def tearDown(self):
        self.server.close()

    def post(self, body=b'{"audio": "secret"}'):
        request = urllib.request.Request(self.url + "/v1/audio/transcriptions", data=body, method="POST")
        request.add_header("Authorization", "Bearer hunter2")
        return self.opener.open(request, timeout=5)

    def test_first_contact_sends_nothing(self):
        with self.assertRaises(urllib.error.URLError) as caught:
            self.post()
        issue = tls.issue_from_error(caught.exception)
        self.assertEqual(issue.kind, "untrusted")
        self.assertEqual(issue.now, self.fp_one)
        self.assertEqual(issue.subject, "one.test.invalid")
        self.assertEqual(self.server.bytes_received(), 0)             # no header, no password, no audio

    def test_pinned_works_and_changed_is_a_hard_stop(self):
        self.trust.load(self.fp_one, self.origin)
        with self.post() as response:
            self.assertEqual(response.status, 200)
        self.assertIn(b"Bearer hunter2", self.server.received[-1])
        self.assertEqual(self.trust.link(self.origin), "pinned")
        self.server.use(*self.two)                                    # same address, another key
        before = self.server.bytes_received()
        with self.assertRaises(urllib.error.URLError) as caught:
            self.post()
        issue = tls.issue_from_error(caught.exception)
        self.assertEqual((issue.kind, issue.pinned), ("changed", self.fp_one))
        self.assertEqual(self.server.bytes_received(), before)
        self.assertIsNotNone(self.trust.blocking_issue(self.url))

    def test_probe_is_handshake_only(self):
        decision = tls.probe(self.url, trust=self.trust)
        self.assertEqual(decision.kind, "untrusted")
        self.trust.approve(decision.issue)
        self.assertEqual(tls.probe(self.url, trust=self.trust).kind, "proceed")
        self.assertEqual(self.server.bytes_received(), 0)
        self.assertIsNone(tls.probe("http://127.0.0.1:1", trust=self.trust))

    def test_pairing_code_never_reaches_an_untrusted_server(self):
        failure = pairing.pair(self.url, "KXPT-7M3Q", opener=self.opener)
        self.assertEqual(failure.kind, "certificate")
        self.assertEqual(self.server.bytes_received(), 0)
        self.trust.approve(failure.issue)
        self.server.status, self.server.body = "201 Created", json.dumps(
            {"key": "wak_testkey", "key_id": "k1", "name": "Whisper Dictate — t"}).encode()
        paired = pairing.pair(self.url, "KXPT-7M3Q", opener=self.opener, name="t")
        self.assertEqual(paired.key, "wak_testkey")
        self.assertIn(b"POST /v1/dictate/pair", self.server.received[-1])
        self.assertNotIn(b"Authorization", self.server.received[-1])     # the code is the only credential

    def test_core_calls_go_through_the_installed_opener(self):
        """`tls.install()` is how the unchanged dictate_core gets pinning: its plain urlopen now refuses too."""
        previous = urllib.request._opener                                 # noqa: SLF001
        try:
            tls.install(self.trust)
            config = core.Config(app_url=self.url, password="hunter2")
            status, _data = core._app_get_json(config, "/api/textmodel")   # noqa: SLF001
            self.assertEqual(status, 0)
            self.assertEqual(self.server.bytes_received(), 0)
            self.trust.load(self.fp_one, self.origin)
            status, _data = core._app_get_json(config, "/api/textmodel")   # noqa: SLF001
            self.assertEqual(status, 200)
        finally:
            urllib.request.install_opener(previous)

    def test_redirects_are_refused(self):
        self.trust.load(self.fp_one, self.origin)
        self.server.status, self.server.body = "302 Found\r\nLocation: https://elsewhere.invalid/", b""
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post()
        self.assertEqual(caught.exception.code, 302)


if __name__ == "__main__":
    unittest.main(verbosity=1)
