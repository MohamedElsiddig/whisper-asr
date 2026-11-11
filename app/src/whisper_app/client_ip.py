"""Q12: the real client address behind the optional HTTPS proxy (docker-compose `app-tls`, deploy/nginx-tls.conf).

Behind that proxy every TLS client reaches the app from the proxy's own address, so a per-address counter (the
access lockout, the pairing-code limit) would treat the whole LAN as one client. nginx already sets `X-Real-IP`
to the address it saw (it *overwrites* any `X-Real-IP` the client sent, so a client behind it cannot forward its
own value). That header is trusted **only when the TCP peer is the proxy**: any other peer can send
any header, so for them the peer itself is the client. A header that is not an IP literal is ignored too.

The proxy is identified by what the compose service name resolves to (cached, never on the hot path of a request
without the header) and/or the addresses and CIDRs in `TRUSTED_PROXY_IPS` (comma separated).

The loopback exemption (`auth.is_loopback`) never uses this: it looks at the TCP peer only, so a proxy can never
turn a remote caller into a trusted loopback one.
"""
import asyncio
import ipaddress
import logging
import socket
import time

log = logging.getLogger(__name__)

PROXY_NAMES = ("app-tls",)
RESOLVE_TTL_SEC = 30.0
RETRY_TTL_SEC = 5.0          # after a lookup that failed or found nothing: try again soon, keep the last good set


def _ip(text):
    """`ipaddress` object for an IP literal (an IPv4-mapped IPv6 one as IPv4), else None."""
    try:
        ip = ipaddress.ip_address((text or "").strip())
    except ValueError:
        return None
    return ip.ipv4_mapped if getattr(ip, "ipv4_mapped", None) else ip


def parse_networks(raw: str) -> list:
    """`TRUSTED_PROXY_IPS`: addresses and CIDRs; a bad entry is skipped with a warning."""
    nets = []
    for part in (raw or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            log.warning("TRUSTED_PROXY_IPS: ignoring %r (not an address or CIDR)", part[:64])
    return nets


class ProxyTrust:
    def __init__(self, extra: str = "", names=PROXY_NAMES, resolver=None, ttl: float = RESOLVE_TTL_SEC,
                 clock=time.monotonic):
        self.networks = parse_networks(extra)
        self.names = tuple(names)
        self.resolver = resolver or self._resolve
        self.ttl = ttl
        self.clock = clock
        self._resolved: set = set()
        self._at: float | None = None
        self._cur_ttl = ttl
        self._lock: asyncio.Lock | None = None

    @staticmethod
    def _resolve(name: str) -> set[str]:
        try:
            return {info[4][0] for info in socket.getaddrinfo(name, None)}
        except OSError:                                   # not in a compose network: nobody is trusted by name
            return set()

    def _stale(self) -> bool:
        return self._at is None or self.clock() - self._at >= self._cur_ttl

    def _lookup(self) -> set:
        found: set = set()
        for name in self.names:
            try:
                addrs = self.resolver(name)
            except Exception:                              # noqa: BLE001 - a failed lookup keeps the last good set
                log.warning("proxy name lookup failed for %s", name)
                continue
            for addr in addrs:
                ip = _ip(addr)
                if ip is not None:
                    found.add(ip)
        return found

    async def refresh(self) -> None:
        """Re-resolve the proxy name when the cache is old. One lookup at a time (a flood of requests carrying an
        `X-Real-IP` header must not start many threads: the executor is shared with the password check); the
        attempt time is set when the lookup starts. A lookup that fails or finds nothing keeps the last good
        addresses and is retried after a short TTL."""
        if not self.names:
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        if not self._stale():
            if self._lock.locked() and not self._resolved:     # the very first lookup is running: wait for it
                async with self._lock:
                    pass
            return
        async with self._lock:
            if not self._stale():                          # another request refreshed it while this one waited
                return
            prev_at, prev_ttl = self._at, self._cur_ttl
            self._at, self._cur_ttl = self.clock(), self.ttl     # attempt time = lookup start
            try:
                found = await asyncio.to_thread(self._lookup)
            except BaseException:                          # cancelled mid-lookup: don't leave a 30 s "fresh" stamp
                self._at, self._cur_ttl = prev_at, prev_ttl
                raise
            if found:
                self._resolved = found
            else:
                self._cur_ttl = min(RETRY_TTL_SEC, self.ttl)

    def trusts(self, peer: str) -> bool:
        """Is this TCP peer the proxy? Cached answers only."""
        ip = _ip(peer)
        if ip is None:
            return False
        return ip in self._resolved or any(ip in net for net in self.networks if net.version == ip.version)

    async def client(self, peer: str, real_ip_header: str | None) -> str:
        """The address to count for a request: `X-Real-IP` when the peer is the proxy and it is an IP, else the peer."""
        if not real_ip_header:
            return peer
        await self.refresh()
        if self.trusts(peer):
            ip = _ip(real_ip_header)
            if ip is not None:
                return str(ip)
        return peer


def request_client_ip(request) -> str:
    """The client address the gate decided on for this request (falls back to the TCP peer)."""
    state = request.scope.get("state") or {}
    return state.get("client_ip") or (request.client.host if request.client else "") or "unknown"
