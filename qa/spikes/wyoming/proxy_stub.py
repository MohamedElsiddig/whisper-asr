#!/usr/bin/env python3
"""P10 S0a (L3): `:10320` logging stub for Home Assistant's Local LLMs plugin — throwaway.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L3, `docs/plans/WYOMING-PLAN.md` §12 (owner, 29 Oct: the optional LM Studio
conversation proxy defaults to port **10320**). This is **not** the proxy: it answers two paths and
records what any client asks for, so that once the owner points the plugin at it the proxy's surface
is built from evidence instead of guesses.

Serves:

| request | answer |
|---|---|
| `GET /v1/models` | `200` with one fake model |
| `POST /v1/chat/completions` | `501` (the stub never talks to an LLM) |
| anything else | `404` |

Logs exactly one line per request, no headers and no bodies (an API key or a prompt must never
land in a log): `proxy <method> <path> <status>`.

Refuses to bind **1234** (LM Studio itself) or the port of the app's configured Wording base URL
(read from `GET {APP_URL}/api/textmodel` at start-up), exit **4** — the form in the plan refuses
those two ports, and this stub proves the check works. The base URL is never printed.

    python proxy_stub.py --port 10320             # serve
    python proxy_stub.py --check-ports            # exit 0 free, 4 busy/unresolved

Exit: 0 served (until SIGTERM) **or** `--check-ports` all clear, 3 the app cannot be read,
4 a refused or busy port, 5 the port is held by something else.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DEFAULT_PORT = 10320
DEFAULT_APP = "http://127.0.0.1:8010"
LM_STUDIO_PORT = 1234
def log(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def wording_port(app_url: str) -> int:
    """The port of the app's configured Wording (LM Studio/Ollama) base URL. Never printed."""
    request = urllib.request.Request(app_url.rstrip("/") + "/api/textmodel", method="GET")
    with urllib.request.urlopen(request, timeout=5) as response:
        data = json.loads(response.read() or b"{}")
    base_url = str(data.get("base_url") or "")
    parts = urlsplit(base_url)
    if parts.port:
        return parts.port
    return 443 if parts.scheme == "https" else 80


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("0.0.0.0", port))
        except OSError:
            return False
    return True


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    status = 400
    method = "?"
    path = "-"
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        method = parts[0]
        path = (parts[1] if len(parts) > 1 else "/").split("?", 1)[0][:128]
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                name, value = line.split(":", 1)
                headers[name.strip().lower()] = value.strip()
        length = int(headers.get("content-length") or 0)
        if length > 1_048_576:
            status = 413
            body = json.dumps({"error": {"message": "too large", "type": "invalid_request_error"}}).encode()
            writer.write(
                f"HTTP/1.1 413 Payload Too Large\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
            )
            await writer.drain()
            return
        if length:
            await reader.readexactly(length)  # read and drop the body: never logged, never stored

        if method == "GET" and path == "/v1/models":
            status = 200
            body = json.dumps(
                {"object": "list", "data": [{"id": "spike-fake-model", "object": "model", "owned_by": "wyoming-spike"}]}
            ).encode()
        elif method == "POST" and path == "/v1/chat/completions":
            status = 501
            body = json.dumps({"error": {"message": "stub", "type": "not_implemented"}}).encode()
        else:
            status = 404
            body = json.dumps({"error": {"message": "not found", "type": "invalid_request_error"}}).encode()

        reason = {200: "OK", 404: "Not Found", 501: "Not Implemented"}.get(status, "Error")
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionResetError, ValueError):
        status = 400
    finally:
        log(f"proxy {method} {path} {status}")
        try:
            writer.close()
        except OSError:
            pass


async def serve(port: int) -> None:
    server = await asyncio.start_server(lambda r, w: handle(r, w), host="0.0.0.0", port=port, limit=16385)
    await server.serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(description="P10 S0a Local LLMs plugin stub (:10320)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--app-url", default=os.environ.get("APP_URL") or DEFAULT_APP)
    parser.add_argument("--check-ports", action="store_true")
    args = parser.parse_args()

    try:
        wording = wording_port(args.app_url)
        resolved = True
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        wording = None
        resolved = False

    refused = sorted({LM_STUDIO_PORT, wording} - {None})
    free = port_is_free(args.port)

    if args.check_ports:
        print(
            json.dumps(
                {
                    "port": args.port,
                    "free": free,
                    "wording_resolved": resolved,
                    "refused_ports": len(refused),
                    "refuses_1234": LM_STUDIO_PORT in refused,
                }
            )
        )
        return 0 if free and resolved and args.port not in refused else 4

    if args.port in refused:
        print(json.dumps({"error": "refused_port", "port": args.port}))
        return 4
    if not resolved:
        print(json.dumps({"error": "wording_unresolved"}))
        return 3
    if not free:
        print(json.dumps({"error": "port_busy", "port": args.port}))
        return 5

    try:
        asyncio.run(serve(args.port))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
