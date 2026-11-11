"""Pair Whisper Dictate with a code (P8.1 item 6, #77-7 B / 77-11) — the twin of the Mac's `Pairing.swift`.

The console shows `ABCD-EFG2` (10 minutes, one use); this app trades it for a per-device `wak_` key with
`POST /v1/dictate/pair` (outside the sign-in gate: the code is the credential). For https the TLS verdict comes first
(`tls.probe`), so a code is never sent to a server the owner has not trusted. The key goes to the keyring; it is never
logged and never passes through the clipboard. Unpair = `DELETE /v1/dictate/pair` with the key as Bearer.
"""
from __future__ import annotations

import dataclasses
import json
import re
import socket
import unicodedata
import urllib.error
import urllib.request

from . import server_url, tls

PATH = "/v1/dictate/pair"
TIMEOUT = 10
PATTERN = re.compile(r"^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$")
MAX_NAME = 64

CODE_DID_NOT_WORK = ("That code didn't work — it may have expired, or the server restarted since it was made. "
                     "Make a new code in the console.")
CODE_ALREADY_USED = "That code was already used. Make a new code in the console."


def normalise_code(raw) -> str | None:
    letters = "".join(ch for ch in str(raw or "").upper() if not ch.isspace() and ch != "\u2212" and unicodedata.category(ch) != "Pd")
    if len(letters) != 8:
        return None
    code = f"{letters[:4]}-{letters[4:]}"
    return code if PATTERN.match(code) else None


def format_typing(raw) -> str:
    letters = "".join(ch for ch in str(raw or "").upper() if not ch.isspace() and ch != "\u2212" and unicodedata.category(ch) != "Pd")[:8]
    return f"{letters[:4]}-{letters[4:]}" if len(letters) > 4 else letters


def device_name(raw=None) -> str:
    """The computer's name, control characters stripped, ≤ 64 characters (the server names the key after it)."""
    text = str(raw if raw is not None else socket.gethostname() or "")
    clean = "".join(ch for ch in text if ch.isprintable()).strip()[:MAX_NAME].strip()
    return clean or "Linux"


def client(version: str) -> str:
    return f"linux/{version}"


@dataclasses.dataclass(frozen=True)
class PairedKey:
    key: str
    key_id: str
    name: str

    def __repr__(self) -> str:                         # the key never ends up in a log line or a traceback
        return f"PairedKey(key_id={self.key_id!r}, name={self.name!r})"

    @property
    def prefix(self) -> str:
        return self.key[:8] + "…"


@dataclasses.dataclass(frozen=True)
class Failure:
    kind: str                    # malformed | bad_code | code_used | key_limit | bad_device | too_many | unsupported
                                 # | http | bad_reply | unreachable | certificate
    detail: str = ""
    retry_after: int | None = None
    issue: tls.Issue | None = None

    @property
    def message(self) -> str:
        k = self.kind
        if k == "malformed":
            return "A code looks like ABCD-EFG2 — check the characters."
        if k == "bad_code":
            return CODE_DID_NOT_WORK
        if k == "code_used":
            return CODE_ALREADY_USED
        if k == "key_limit":
            return "This server has reached its limit of API keys. Revoke one in the console, then try again."
        if k == "bad_device":
            return "The server didn't accept this computer's name. Try again, or use a key instead."
        if k == "too_many":
            return (f"Too many tries — wait {self.retry_after} s, then try again." if self.retry_after
                    else "Too many tries — wait a minute, then try again.")
        if k == "unsupported":
            return "This server is too old to pair with a code. Update Whisper ASR, or use a key instead."
        if k == "http":
            return f"The server answered HTTP {self.detail}."
        if k == "bad_reply":
            return "The server's answer had no key. Try again."
        if k == "certificate":
            return self.issue.message if self.issue else "The server's certificate could not be read."
        return f"Can't reach the server{' (' + self.detail + ')' if self.detail else ''}."


def request_body(code: str, name: str, version: str) -> bytes:
    return json.dumps({"code": code, "device": {"name": device_name(name), "client": client(version)}},
                      sort_keys=True).encode("utf-8")


def _error_code(data) -> str:
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and isinstance(err.get("code"), str):
            return err["code"]
        if isinstance(data.get("code"), str):
            return data["code"]
    return ""


def classify(status: int, data, headers=None) -> PairedKey | Failure:
    if status == 201:
        key = data.get("key") if isinstance(data, dict) else None
        if not isinstance(key, str) or not key:
            return Failure("bad_reply")
        return PairedKey(key, str(data.get("key_id") or ""), str(data.get("name") or ""))
    code = _error_code(data)
    if status == 401:
        return Failure("bad_code")
    if status == 409:
        return Failure("code_used" if code == "code_used" else "key_limit")
    if status == 422:
        return Failure("bad_device")
    if status == 429:
        after = None
        try:
            after = int((headers or {}).get("Retry-After"))
        except (TypeError, ValueError):
            after = None
        return Failure("too_many", retry_after=after)
    if status in (404, 405):
        return Failure("unsupported")
    return Failure("http", str(status))


def _url(app_url: str) -> str | None:
    if server_url.parse(app_url) is None:
        return None
    return str(app_url).strip().rstrip("/") + PATH


def pair(app_url: str, raw_code: str, *, name: str | None = None, version: str = "1.1.0",
         trust: tls.TrustStore | None = None, opener=None) -> PairedKey | Failure:
    """Blocking (call it off the GTK thread). For https the TLS verdict is checked before the code is sent."""
    code = normalise_code(raw_code)
    if code is None:
        return Failure("malformed")
    url = _url(app_url)
    if url is None:
        return Failure("unreachable", "the address is not valid")
    opener = opener or tls.build_opener(trust)
    request = urllib.request.Request(url, data=request_body(code, name, version), method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            status, payload, headers = int(response.status), response.read(64 * 1024), dict(response.headers)
    except urllib.error.HTTPError as exc:
        status, headers = int(exc.code), dict(exc.headers or {})
        try:
            payload = exc.read(64 * 1024)
        except OSError:
            payload = b""
        exc.close()
    except (urllib.error.URLError, OSError) as exc:
        issue = tls.issue_from_error(exc)
        if issue is not None:
            return Failure("certificate", issue=issue)
        reason = getattr(exc, "reason", exc)
        return Failure("unreachable", reason.__class__.__name__ if not isinstance(reason, str) else reason)
    try:
        data = json.loads(payload.decode("utf-8", "replace")) if payload else None
    except ValueError:
        data = None
    return classify(status, data, headers)


def unpair(app_url: str, key: str, *, trust: tls.TrustStore | None = None, opener=None) -> str:
    """'revoked' | 'already_gone' | 'not_reached' — the keyring item goes either way (the caller deletes it)."""
    url = _url(app_url)
    if url is None:
        return "not_reached"
    opener = opener or tls.build_opener(trust)
    request = urllib.request.Request(url, method="DELETE")
    request.add_header("Authorization", f"Bearer {key}")
    request.add_header("Accept", "application/json")
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        exc.close()
    except (urllib.error.URLError, OSError):
        return "not_reached"
    if status in (200, 204):
        return "revoked"
    if status in (401, 404, 410):
        return "already_gone"
    return "not_reached"
