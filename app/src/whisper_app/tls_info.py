"""Item 6: what the console can say about its own HTTPS certificate (`make tls`, scripts/tls.sh).

The app container sees only `run/tls/public/` (compose mounts that directory at `/tls-public`, read-only; never
`server.key`): `server.crt` and `spki_sha256`. Clients pin the **SPKI hash**: base64 of SHA-256 over the DER of the
leaf certificate's SubjectPublicKeyInfo element. The same walk is in the Swift and Linux clients, and
`dictate/testdata/tls_pins.json` holds the shared vectors every implementation must reproduce.

`read(dir, host, port)` -> TlsInfo `{url, spki_sha256, short, names, not_after}`, or None when `spki_sha256` is
missing (HTTPS was never set up). It never raises: a certificate it can't read gives fewer fields, not an error.
"""
import base64
import hashlib
import logging
import os
import ssl
from datetime import datetime, timezone

log = logging.getLogger(__name__)

SPKI_FILE = "spki_sha256"
CERT_FILE = "server.crt"
MAX_FILE = 64 * 1024


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read(MAX_FILE)
    except OSError:
        return None


# ---- DER: just enough of X.509 to find the SPKI -------------------------------------------------------------
def _tlv(buf: bytes, pos: int) -> tuple[int, int, int]:
    """(tag, content start, content end) of the element at `pos`; ValueError when it doesn't fit."""
    if pos + 2 > len(buf):
        raise ValueError("truncated DER")
    tag, first = buf[pos], buf[pos + 1]
    start = pos + 2
    if first < 0x80:
        length = first
    else:
        n = first & 0x7F
        if n == 0 or n > 4 or start + n > len(buf):
            raise ValueError("bad DER length")
        length = int.from_bytes(buf[start:start + n], "big")
        start += n
    end = start + length
    if end > len(buf):
        raise ValueError("truncated DER")
    return tag, start, end


def spki_der(cert_der: bytes) -> bytes:
    """The SubjectPublicKeyInfo element (header included) of a DER certificate. Handles v1 (no `[0]` version)."""
    tag, start, _ = _tlv(cert_der, 0)
    if tag != 0x30:
        raise ValueError("not a certificate")
    tag, tbs_start, tbs_end = _tlv(cert_der, start)       # tbsCertificate
    if tag != 0x30:
        raise ValueError("not a certificate")
    pos = tbs_start
    tag, _, end = _tlv(cert_der, pos)
    if tag == 0xA0:                                         # the optional [0] version is absent in a v1 certificate
        pos = end
    for _ in range(5):                                      # serial, signature, issuer, validity, subject
        _, _, pos = _tlv(cert_der, pos)
    tag, _, end = _tlv(cert_der, pos)
    if tag != 0x30 or end > tbs_end:
        raise ValueError("no SubjectPublicKeyInfo")
    return cert_der[pos:end]


def spki_sha256_b64(cert_der: bytes) -> str:
    return base64.b64encode(hashlib.sha256(spki_der(cert_der)).digest()).decode("ascii")


def short(spki_b64: str) -> str:
    """The first 32 hex characters, upper case, in 8 groups of 4 (`AB12 CD34 …`)."""
    hexed = base64.b64decode(spki_b64).hex().upper()[:32]
    return " ".join(hexed[i:i + 4] for i in range(0, 32, 4))


def _valid_hash(text: str) -> bool:
    try:
        return len(base64.b64decode(text, validate=True)) == 32
    except ValueError:
        return False


def _cert_der(path: str) -> bytes | None:
    raw = _read(path)
    if not raw:
        return None
    try:
        return ssl.PEM_cert_to_DER_cert(raw.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None


def _decode(path: str) -> dict:
    """SANs and expiry of the PEM certificate; `ssl`'s own decoder (no extra library). {} when it can't."""
    try:
        return ssl._ssl._test_decode_cert(path)           # noqa: SLF001 - stable CPython helper, read-only
    except Exception:                                      # noqa: BLE001 - the card must still show the fingerprint
        log.warning("tls: could not decode %s", CERT_FILE)
        return {}


def _not_after(text) -> str | None:
    try:
        return datetime.fromtimestamp(ssl.cert_time_to_seconds(text), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError):
        return None


def fingerprint(directory: str) -> str | None:
    """The pinned SPKI hash (base64) for the console's certificate, None when `make tls` was never run."""
    text = (_read(os.path.join(directory, SPKI_FILE)) or b"").decode("ascii", "replace").strip()
    if not text:
        return None
    if _valid_hash(text):
        return text
    der = _cert_der(os.path.join(directory, CERT_FILE))        # a damaged hash file: recompute from the certificate
    try:
        return spki_sha256_b64(der) if der else None
    except ValueError:
        return None


def pairing_block(directory: str) -> dict | None:
    """`{spki_sha256, short}` for a pairing response, None without HTTPS."""
    fp = fingerprint(directory)
    return {"spki_sha256": fp, "short": short(fp)} if fp else None


def read(directory: str, host: str, port: int) -> dict | None:
    fp = fingerprint(directory)
    if fp is None:
        return None
    info = _decode(os.path.join(directory, CERT_FILE)) if os.path.exists(os.path.join(directory, CERT_FILE)) else {}
    names = [str(v) for _, v in info.get("subjectAltName", ()) if isinstance(v, str)]
    shown = f"[{host}]" if ":" in host else host
    return {"url": f"https://{shown}:{port}", "spki_sha256": fp, "short": short(fp), "names": names,
            "not_after": _not_after(info.get("notAfter"))}
