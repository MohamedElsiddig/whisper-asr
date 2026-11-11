"""What APP_URL may be (P8.1 item 6, plan §2.4) — the Python twin of the Mac's `ServerURL.swift`.

Shared vectors: dictate/testdata/server_url_policy.json. The origin is what a credential (keyring item) and a TLS pin
belong to. Plain http to a real domain is refused on the Mac because macOS blocks it; Linux keeps the same rule so both
apps answer the same for the same address.
"""
from __future__ import annotations

import dataclasses
import re

PLAIN_WARNING = "Not encrypted — someone on this network could read your dictations and the key."
DOMAIN_REFUSAL = "Use https:// for a domain name — plain http is refused for a real domain."
MALFORMED = "Use a full address, e.g. http://127.0.0.1:9000"
LOCAL_URL = "http://127.0.0.1:9000"       # "Whisper ASR runs on this computer" (77-11)

KEY_PREFIX = "wak_"

_HOST_RE = re.compile(r"^[a-z0-9.-]+$")
_IPV6_RE = re.compile(r"^[0-9a-f:.]+$")


@dataclasses.dataclass(frozen=True)
class ServerAddress:
    scheme: str
    host: str               # lower-case, IPv6 without brackets
    port: int | None

    @property
    def is_https(self) -> bool:
        return self.scheme == "https"

    @property
    def is_ipv4(self) -> bool:
        return is_ipv4(self.host)

    @property
    def is_ipv6(self) -> bool:
        return ":" in self.host

    @property
    def is_loopback(self) -> bool:
        return self.host == "localhost" or self.host == "::1" or (self.is_ipv4 and self.host.startswith("127."))

    @property
    def origin(self) -> str:
        return origin(self.scheme, self.host, self.port)

    @property
    def display_host(self) -> str:
        return f"[{self.host}]" if self.is_ipv6 else self.host


def is_ipv4(host: str) -> bool:
    parts = host.split(".")
    return len(parts) == 4 and all(p.isascii() and p.isdigit() and 0 < len(p) <= 3 and int(p) <= 255 for p in parts)


def parse(raw) -> ServerAddress | None:
    """Strict: http/https, letters/digits/`.`/`-` or an IPv6 literal, port 1..65535, no spaces, no credentials."""
    text = str(raw or "").strip()
    if not text or any(ch.isspace() or ord(ch) < 0x20 for ch in text) or "://" not in text:
        return None
    scheme, rest = text.split("://", 1)
    scheme = scheme.lower()
    if scheme not in ("http", "https"):
        return None
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if not authority or "@" in authority:
        return None
    port_text = None
    if authority.startswith("["):
        close = authority.find("]")
        if close < 0:
            return None
        host = authority[1:close].lower()
        after = authority[close + 1:]
        if after:
            if not after.startswith(":"):
                return None
            port_text = after[1:]
        if not host or ":" not in host or not _IPV6_RE.match(host):
            return None
    else:
        host, sep, tail = authority.partition(":")
        host = host.lower()
        if sep:
            port_text = tail
        if not host or not _HOST_RE.match(host):
            return None
    port = None
    if port_text is not None:
        if not port_text or not (port_text.isascii() and port_text.isdigit()):
            return None
        port = int(port_text)
        if not 1 <= port <= 65535:
            return None
    return ServerAddress(scheme, host, port)


def origin(scheme: str, host: str, port: int | None) -> str:
    """`scheme://host[:port]`, lower-case, the scheme's default port left out (the keyring account and pin key)."""
    s = scheme.lower()
    h = host.lower()
    if ":" in h and not h.startswith("["):
        h = f"[{h}]"
    default = 443 if s == "https" else 80
    return f"{s}://{h}:{port}" if port is not None and port != default else f"{s}://{h}"


def origin_of(url) -> str | None:
    address = parse(url)
    return address.origin if address else None


def display_host(url) -> str:
    address = parse(url)
    if address:
        return address.display_host
    text = str(url or "").replace("https://", "").replace("http://", "")
    return text.split("/")[0] if text else ""


def is_remote(url) -> bool:
    address = parse(url)
    return bool(address) and not address.is_loopback


def evaluate(raw) -> tuple[str, str]:
    """('allow'|'warn'|'refuse', the sentence for the row; '' for allow)."""
    address = parse(raw)
    if address is None:
        return "refuse", MALFORMED
    if address.is_https or address.is_loopback:
        return "allow", ""
    if address.is_ipv4 or address.is_ipv6 or address.host.endswith(".local") or "." not in address.host:
        return "warn", PLAIN_WARNING
    return "refuse", DOMAIN_REFUSAL


def credential_kind(secret: str) -> str:
    """'none' | 'key' | 'password'."""
    if not secret:
        return "none"
    return "key" if secret.startswith(KEY_PREFIX) else "password"


def password_blocked(app_url: str, credential: str, allow_plain_password: str) -> bool:
    """The console password would cross the network unencrypted and the owner hasn't said Send Anyway for it."""
    address = parse(app_url)
    if credential != "password" or address is None or address.is_https or address.is_loopback:
        return False
    return allow_plain_password != address.origin
