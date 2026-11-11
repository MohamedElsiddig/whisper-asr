#!/usr/bin/env python3
"""Throwaway upstream for dictate/mac/test_tls.sh: records EVERY request it receives and answers the three routes
Whisper Dictate uses plausibly (canned text, no model). Control routes (/__log /__mode /__reset) are only reached
directly by the test runner on its own published port, never through nginx. Not part of the product."""
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "wak_QA77BTESTKEY0000000000000000000000000000"
lock = threading.Lock()
log = []
mode = {"state": "ok", "retry_after": None, "redirect": None, "need_auth": True}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   # keep-alive, so connection reuse is real

    def log_message(self, *a):
        pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        got = 0
        while got < n:
            chunk = self.rfile.read(min(1 << 20, n - got))
            if not chunk:
                break
            got += len(chunk)
        return got

    def _send(self, status, obj=None, headers=None):
        raw = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _handle(self):
        path = self.path.split("?")[0]
        if path.startswith("/__"):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            with lock:
                if path == "/__log":
                    return self._send(200, list(log))
                if path == "/__reset":
                    log.clear()
                    return self._send(200, {"ok": True})
                if path == "/__mode":
                    mode.update(json.loads(body or b"{}"))
                    return self._send(200, dict(mode))
            return self._send(404, {})
        size = self._body()
        auth = self.headers.get("Authorization") or ""
        with lock:
            log.append({"method": self.command, "path": path, "body_len": size,
                        "auth": auth[:12], "host": self.headers.get("Host") or ""})
            m = dict(mode)
        if m["redirect"]:
            return self._send(307, {}, {"Location": m["redirect"] + path})
        if path == "/v1/dictate/pair" and self.command == "POST":
            return self._send(201, {"key": KEY, "key_id": "k1", "name": "Whisper Dictate — QA", "scopes": ["v1"],
                                    "app": {"version": "0.0-qa"}})
        if path == "/v1/dictate/pair" and self.command == "DELETE":
            return self._send(204)
        authed = auth == "Bearer " + KEY or auth == "Bearer qa-password"
        if m["need_auth"] and not authed:
            return self._send(401, {"error": {"code": "unauthorized"}})
        if path == "/v1/dictate/state":
            if m["state"] == "401":
                return self._send(401, {"error": {"code": "unauthorized"}})
            if m["state"] == "429":
                return self._send(429, {"error": {"code": "locked_out"}},
                                  {"Retry-After": str(m["retry_after"] or 30)})
            return self._send(200, {
                "app": {"name": "Whisper ASR", "version": "0.0-qa"},
                "auth": {"via": "key" if auth.startswith("Bearer wak_") else "password",
                         "key": {"id": "k1", "name": "Whisper Dictate — QA", "prefix": "wak_QA77"}
                         if auth.startswith("Bearer wak_") else None,
                         "can_change_settings": not auth.startswith("Bearer wak_")},
                "worker": {"online": True, "model": "large-v3-turbo", "loaded_model": None},
                "vocabulary": {"on": True, "budget": 550, "terms": [{"term": "Alpha", "enabled": True}]},
                "text_model": {}, "gpu_share": {"policy": "yield"}, "assistant": {"enabled": True},
                "preview": {"enabled": True}, "history": {"enabled": True}})
        if path in ("/v1/audio/transcriptions", "/v1/audio/translations") and self.command == "POST":
            return self._send(200, {"text": "canned test transcript"})
        return self._send(404, {"error": {"code": "not_found"}})

    do_GET = do_POST = do_DELETE = do_PUT = _handle


ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
