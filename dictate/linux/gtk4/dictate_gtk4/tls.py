"""Certificate pinning for a self-signed Whisper ASR server (P8.1 item 6) — the twin of the Mac's `TLS.swift`.

The identity of a server is SHA-256 over its leaf certificate's SubjectPublicKeyInfo (the key, not the certificate).
A small DER walker finds the SPKI; shared vectors: dictate/testdata/tls_pins.json. `TrustStore` keeps one pin per
origin and judges each handshake with the Mac's rules:

    pin and same key            → proceed (hostname/SAN not needed)
    pin and another key         → HARD STOP (`changed`): nothing is sent, nothing is recorded
    no pin, system CA trusts it → proceed
    no pin, not trusted         → stop and ask (`untrusted`, trust on first use)
    a CA vouched for the origin earlier this run, now an untrusted other key → `changed` (Mac review S1)

`PinnedHTTPSHandler` puts that verdict between the TLS handshake and the first byte of the request, so a request body
(audio, a pairing code, a password) never reaches a server the owner has not approved. `install()` makes it the
process-wide urllib opener, which is how `dictate_core.py` (unchanged) gets pinning for every call it makes.
"""
from __future__ import annotations

import base64
import dataclasses
import datetime
import functools
import hashlib
import http.client
import socket
import ssl
import threading
import urllib.error
import urllib.request

from . import server_url


# --------------------------------------------------------------------------- fingerprints
@dataclasses.dataclass(frozen=True)
class Fingerprint:
    sha256: bytes

    @classmethod
    def from_pin(cls, pin) -> "Fingerprint | None":
        text = str(pin or "").strip()
        if not text.startswith("sha256/"):
            return None
        try:
            raw = base64.b64decode(text[7:], validate=True)
        except (ValueError, TypeError):
            return None
        return cls(raw) if len(raw) == 32 else None

    @property
    def pin(self) -> str:
        return "sha256/" + base64.b64encode(self.sha256).decode("ascii")

    @property
    def b64(self) -> str:
        return base64.b64encode(self.sha256).decode("ascii")

    @property
    def hex(self) -> str:
        return self.sha256.hex().upper()

    @property
    def short(self) -> str:
        """The first 32 hex characters as 8 groups of 4 — the form the console shows too."""
        h = self.hex[:32]
        return " ".join(h[i:i + 4] for i in range(0, 32, 4))

    @property
    def short_lines(self) -> tuple[str, str]:
        groups = self.short.split(" ")
        return " ".join(groups[:4]), " ".join(groups[4:])


@dataclasses.dataclass(frozen=True)
class CertificateInfo:
    fingerprint: Fingerprint
    subject: str
    not_after: datetime.datetime | None


# --------------------------------------------------------------------------- DER
def _node(b: bytes, i: int, limit: int):
    """(tag, start, content_start, end) or None."""
    if i < 0 or i + 2 > limit or limit > len(b):
        return None
    tag = b[i]
    if tag & 0x1F == 0x1F:
        return None
    length = b[i + 1]
    p = i + 2
    if length & 0x80:
        n = length & 0x7F
        if n < 1 or n > 4 or p + n > limit:
            return None
        length = int.from_bytes(b[p:p + n], "big")
        p += n
    if p + length > limit:
        return None
    return tag, i, p, p + length


def _children(b: bytes, node):
    out = []
    p = node[2]
    while p < node[3]:
        child = _node(b, p, node[3])
        if child is None:
            return None
        out.append(child)
        p = child[3]
    return out


def _string(b: bytes, node) -> str:
    raw = b[node[2]:node[3]]
    if node[0] == 0x1E:
        return raw.decode("utf-16-be", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _subject(b: bytes, name) -> str:
    cn = org = None
    for rdn in _children(b, name) or []:
        for atv in _children(b, rdn) or []:
            parts = _children(b, atv)
            if not parts or len(parts) != 2 or parts[0][0] != 0x06:
                continue
            oid = b[parts[0][2]:parts[0][3]]
            if oid == b"\x55\x04\x03" and cn is None:
                cn = _string(b, parts[1])
            if oid == b"\x55\x04\x0a" and org is None:
                org = _string(b, parts[1])
    return cn or org or ""


def _not_after(b: bytes, validity) -> datetime.datetime | None:
    times = _children(b, validity)
    if not times or len(times) != 2:
        return None
    tag, _s, cs, end = times[1]
    text = b[cs:end].decode("ascii", "replace").rstrip("Z")
    if not text.isdigit():
        return None
    if tag == 0x17:
        if len(text) not in (10, 12):
            return None
        text = ("19" if int(text[:2]) >= 50 else "20") + text
    elif tag != 0x18:
        return None
    if len(text) == 12:
        text += "00"
    if len(text) != 14:
        return None
    try:
        return datetime.datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def parse_certificate(der) -> CertificateInfo | None:
    """None for anything that is not a well-formed certificate (empty, truncated, other DER) — never raises."""
    if not isinstance(der, (bytes, bytearray)) or not der:
        return None
    b = bytes(der)
    cert = _node(b, 0, len(b))
    if cert is None or cert[0] != 0x30:
        return None
    top = _children(b, cert)
    if not top or top[0][0] != 0x30:
        return None
    fields = _children(b, top[0])
    if fields is None:
        return None
    i = 1 if fields and fields[0][0] == 0xA0 else 0
    if len(fields) < i + 6 or fields[i + 5][0] != 0x30:
        return None
    spki = fields[i + 5]
    digest = hashlib.sha256(b[spki[1]:spki[3]]).digest()
    return CertificateInfo(Fingerprint(digest), _subject(b, fields[i + 4]), _not_after(b, fields[i + 3]))


# --------------------------------------------------------------------------- verdicts
@dataclasses.dataclass(frozen=True)
class Issue:
    """`untrusted` (first contact: ask) or `changed` (a pinned origin showed another key: hard stop)."""
    kind: str
    origin: str
    now: Fingerprint
    pinned: Fingerprint | None = None
    subject: str = ""
    not_after: datetime.datetime | None = None

    @property
    def host(self) -> str:
        return server_url.display_host(self.origin)

    @property
    def message(self) -> str:
        if self.kind == "changed":
            return (f"The certificate of {self.host} changed — nothing was sent. Review it in Settings → Connection "
                    "before you trust it again.")
        return f"{self.host} uses a certificate this app hasn't trusted yet — nothing was sent."


@dataclasses.dataclass(frozen=True)
class Decision:
    kind: str                    # proceed | untrusted | changed
    link: str = ""               # pinned | ca (proceed only)
    issue: Issue | None = None


class TrustStore:
    """One pin per origin and the verdict on each handshake. Thread-safe (urllib calls come from worker threads)."""

    def __init__(self, pins: dict | None = None):
        self._lock = threading.Lock()
        self._pins: dict[str, Fingerprint] = dict(pins or {})
        self._issues: dict[str, Issue] = {}
        self._links: dict[str, str] = {}
        self._ca_keys: dict[str, Fingerprint] = {}
        self.on_pin_change = None          # (origin, Fingerprint | None) -> None, after approve/forget

    def pin(self, origin: str) -> Fingerprint | None:
        with self._lock:
            return self._pins.get(origin)

    def issue(self, origin: str) -> Issue | None:
        with self._lock:
            return self._issues.get(origin)

    def link(self, origin: str) -> str | None:
        with self._lock:
            return self._links.get(origin)

    def load(self, pin: Fingerprint | None, origin: str) -> None:
        """A pin read from dictate.conf (no callback). The same pin again changes nothing (a changed certificate stays
        a hard stop across the re-read every take does); a different pin drops this origin's verdicts and CA memory."""
        with self._lock:
            differs = self._pins.get(origin) != pin
            if not differs:
                return                   # re-reading an unchanged dictate.conf keeps this run's verdicts
            if pin is None:
                self._pins.pop(origin, None)
            else:
                self._pins[origin] = pin
            self._issues.pop(origin, None)
            self._links.pop(origin, None)
            self._ca_keys.pop(origin, None)

    def approve(self, issue: Issue) -> None:
        """Trust This Server / Trust the New Certificate."""
        self._set(issue.now, issue.origin)

    def forget(self, origin: str) -> None:
        self._set(None, origin)

    def _set(self, pin: Fingerprint | None, origin: str) -> None:
        with self._lock:
            if pin is None:
                self._pins.pop(origin, None)
            else:
                self._pins[origin] = pin
            self._issues.pop(origin, None)
            self._links.pop(origin, None)
            self._ca_keys.pop(origin, None)
            callback = self.on_pin_change
        if callback is not None:
            callback(origin, pin)

    def decide(self, origin: str, leaf: CertificateInfo, system_trusted: bool) -> Decision:
        with self._lock:
            self._issues.pop(origin, None)
            self._links.pop(origin, None)
            pinned = self._pins.get(origin)
            if pinned is not None:
                if pinned == leaf.fingerprint:
                    self._links[origin] = "pinned"
                    return Decision("proceed", "pinned")
                issue = Issue("changed", origin, leaf.fingerprint, pinned=pinned)
                self._issues[origin] = issue
                return Decision("changed", issue=issue)
            if system_trusted:
                self._links[origin] = "ca"
                self._ca_keys[origin] = leaf.fingerprint
                return Decision("proceed", "ca")
            seen = self._ca_keys.get(origin)
            if seen is not None and seen != leaf.fingerprint:
                issue = Issue("changed", origin, leaf.fingerprint, pinned=seen)
                self._issues[origin] = issue
                return Decision("changed", issue=issue)
            issue = Issue("untrusted", origin, leaf.fingerprint, subject=leaf.subject, not_after=leaf.not_after)
            self._issues[origin] = issue
            return Decision("untrusted", issue=issue)

    def blocking_issue(self, url: str) -> Issue | None:
        """The issue that must stop a take before it records (77-12: certificate changed → Start disabled)."""
        origin = server_url.origin_of(url)
        if origin is None or not origin.startswith("https://"):
            return None
        return self.issue(origin)


SHARED = TrustStore()


class CertificateStop(ssl.SSLError):
    """The handshake finished but the verdict was not `proceed`: the connection is closed before any byte is sent."""

    def __init__(self, issue: Issue | None, reason: str = ""):
        super().__init__(reason or (issue.message if issue else "the server's certificate could not be read"))
        self.issue = issue


@functools.lru_cache(maxsize=1)
def _contexts():
    """Built once: loading the system CA store per handshake is the slow part."""
    verified = ssl.create_default_context()
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    return verified, unverified


def handshake(host: str, port: int, *, trust: TrustStore, timeout: float, connect=None) -> ssl.SSLSocket:
    """TCP + TLS + the verdict. Returns the verified socket or raises CertificateStop / OSError."""
    connect = connect or (lambda: socket.create_connection((host, port), timeout))
    origin = server_url.origin("https", host.strip("[]"), port)
    verified, unverified = _contexts()
    raw = connect()
    try:
        tls = verified.wrap_socket(raw, server_hostname=host.strip("[]"))
        system_trusted = True
    except ssl.SSLCertVerificationError:
        raw.close()
        raw = connect()
        tls = unverified.wrap_socket(raw, server_hostname=host.strip("[]"))
        system_trusted = False
    except BaseException:
        raw.close()
        raise
    info = parse_certificate(tls.getpeercert(binary_form=True))
    if info is None:
        tls.close()
        raise CertificateStop(None)
    decision = trust.decide(origin, info, system_trusted)
    if decision.kind != "proceed":
        tls.close()
        raise CertificateStop(decision.issue)
    return tls


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port=None, *, trust: TrustStore | None = None, **kwargs):
        kwargs.pop("context", None)
        kwargs.pop("check_hostname", None)
        super().__init__(host, port, **kwargs)
        self._trust = trust or SHARED

    def connect(self):                                   # noqa: D401 — http.client hook
        timeout = self.timeout if isinstance(self.timeout, (int, float)) else None

        def tcp():
            return socket.create_connection((self.host, self.port), timeout, self.source_address)

        self.sock = handshake(self.host, self.port, trust=self._trust, timeout=timeout, connect=tcp)


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, trust: TrustStore | None = None):
        super().__init__()
        self.trust = trust or SHARED

    def https_open(self, req):
        trust = self.trust

        def factory(host, **kwargs):
            return PinnedHTTPSConnection(host, trust=trust, **kwargs)

        return self.do_open(factory, req)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The contract has no redirects, and one could carry the Bearer to another origin (Mac review W1)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect refused ({code})", headers, fp)


def build_opener(trust: TrustStore | None = None):
    # No proxy: a CONNECT tunnel would put a proxy between the pin check and the server; the app is on the LAN.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), PinnedHTTPSHandler(trust), NoRedirect())


def install(trust: TrustStore | None = None) -> None:
    """Every `urllib.request.urlopen` in this process (dictate_core included) goes through the pin check."""
    urllib.request.install_opener(build_opener(trust))


def issue_from_error(exc) -> Issue | None:
    """The certificate issue inside a urllib error (URLError(reason=CertificateStop)), if that is what it was."""
    seen = 0
    while exc is not None and seen < 4:
        if isinstance(exc, CertificateStop):
            return exc.issue
        exc = getattr(exc, "reason", None) or exc.__cause__ or exc.__context__
        seen += 1
    return None


def probe(url: str, *, trust: TrustStore | None = None, timeout: float = 5.0) -> Decision | None:
    """Handshake only (nothing sent): the verdict for an https URL, None for http or an unreachable server."""
    address = server_url.parse(url)
    if address is None or not address.is_https:
        return None
    trust = trust or SHARED
    try:
        sock = handshake(address.host, address.port or 443, trust=trust, timeout=timeout)
    except CertificateStop as stop:
        if stop.issue is None:
            return None
        return Decision(stop.issue.kind, issue=stop.issue)
    except OSError:
        return None
    sock.close()
    return Decision("proceed", trust.link(address.origin) or "")
