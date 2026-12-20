"""P10 MW3: the Wyoming network switch, pure logic (design #56b, docs/plans/WYOMING-PLAN.md §3.5/§5, owner 29 Oct "all
settings from the UI"). No I/O here: the API (wyoming_api.py) and the host helper side (host.py) feed it what they
read, so every rule is unit-testable.

Two modes: `local` (WYOMING_BIND=127.0.0.1, "Only this machine") and `lan` (one IPv4 address of this machine that
the host helper detected). Applying either writes COMPOSE_FILE (+ deploy/compose.wyoming.yml), WYOMING_BIND and
WYOMING_PORTS into .env through the helper action `wyoming_network` and recreates the app (worker/wyoming-network.sh).
"Turn off" is `local`: the publish stays, on 127.0.0.1 only. APP_BIND is never part of this.

What the app knows after its own restart:
  running   NetConfig (the env compose gave this process: WYOMING_BIND / WYOMING_PORTS / WYOMING_PUBLISHED)
  desired   host.json `wyoming_env` {override, bind, ports} — what .env holds now (the helper reads it on detect)
  last      the newest done `wyoming_network` status file (`params`)
`restart_needed` = desired differs from running (someone edited .env, or an apply's restart never happened).
"""
import ipaddress
from dataclasses import dataclass

from .wyoming_listeners import DEFAULT_PORTS, MAX_PORT_SPAN, NetConfig

MODES = ("local", "lan")
LOCAL_BIND = "127.0.0.1"
KINDS = ("wifi", "ethernet", "docker", "vpn", "link_local", "other")
UNUSABLE = ("docker", "vpn", "link_local")          # greyed in the address picker, refused on apply
PREFERRED = ("ethernet", "wifi")                    # recommended when no usable address carries the default route
STATES = ("unpublished", "local", "lan", "applying", "pending", "restart_needed")
PENDING_KEY = "wyoming_network_pending"
ACTIVE = ("queued", "running")


class NetworkError(Exception):
    """A refused network change: HTTP status, a stable `code`, the input it is about (`field`) and extra keys."""

    def __init__(self, status: int, code: str, message: str, field: str | None = None, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.field, self.extra = status, code, message, field, extra


@dataclass(frozen=True)
class Plan:
    mode: str
    bind: str
    port_from: int
    port_to: int

    @property
    def ports(self) -> str:
        """The helper's form: "10310-10319"."""
        return f"{self.port_from}-{self.port_to}"

    def public(self) -> dict:
        return {"mode": self.mode, "bind": self.bind, "ports": {"from": self.port_from, "to": self.port_to}}


def strict_ipv4(value) -> ipaddress.IPv4Address | None:
    """A dotted quad written exactly as Python prints it (no leading zeros, no spaces), else None."""
    if not isinstance(value, str):
        return None
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        return None
    return addr if str(addr) == value else None


def unicast(addr: ipaddress.IPv4Address) -> bool:
    """An address a host can bind and a peer can reach: never 0.0.0.0, loopback, multicast, 240/4 or broadcast."""
    return not (addr.is_unspecified or addr.is_loopback or addr.is_multicast or addr.is_reserved
                or str(addr) == "255.255.255.255")


def parse_ports(value) -> tuple[int, int] | None:
    """"10310-10319" -> (10310, 10319); None for anything else (no defaulting here)."""
    if not isinstance(value, str) or value.count("-") != 1:
        return None
    lo, hi = value.split("-")
    if not (lo.isdigit() and hi.isdigit()):
        return None
    return int(lo), int(hi)


def ports_view(value) -> dict | None:
    p = parse_ports(value)
    return {"from": p[0], "to": p[1]} if p else None


def params_view(params) -> dict | None:
    """A status file's `params` {mode, bind, ports: "a-b"} -> {mode, bind, ports: {from, to}} (None when odd)."""
    if not isinstance(params, dict):
        return None
    mode, bind, ports = params.get("mode"), params.get("bind"), ports_view(params.get("ports"))
    if mode not in MODES or strict_ipv4(bind) is None or ports is None:
        return None
    return {"mode": mode, "bind": bind, "ports": ports}


# ---------------------------------------------------------------- validation (POST /api/wyoming/network)
def validate(mode, bind, ports, net: NetConfig) -> Plan:
    """Everything that needs no helper: mode, bind format, the port range (default: the running range)."""
    if mode not in MODES:
        raise NetworkError(422, "invalid_mode", 'mode must be "local" or "lan"', "mode")
    if mode == "local":
        if bind not in (None, LOCAL_BIND):
            raise NetworkError(422, "invalid_bind", "local always means 127.0.0.1; send no bind", "bind")
        bind = LOCAL_BIND
    else:
        addr = strict_ipv4(bind)
        if addr is None:
            raise NetworkError(422, "invalid_bind", "bind must be one IPv4 address of this machine, e.g. 192.168.1.50",
                               "bind")
        if not unicast(addr):
            raise NetworkError(422, "invalid_bind", f"{bind} can't be used: pick one address of this machine "
                               "(never 0.0.0.0 or 127.0.0.1)", "bind")
    lo, hi = _ports(ports, net)
    return Plan(mode, bind, lo, hi)


def _ports(ports, net: NetConfig) -> tuple[int, int]:
    if ports is None:
        return net.port_from, net.port_to
    if not isinstance(ports, dict) or set(ports) != {"from", "to"}:
        raise NetworkError(422, "invalid_ports", 'ports must be {"from": 10310, "to": 10319}', "ports")
    lo, hi = ports["from"], ports["to"]
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (lo, hi)) or not 1024 <= lo <= hi <= 65535:
        raise NetworkError(422, "invalid_ports", "ports must be whole numbers from 1024 to 65535, lowest first",
                           "ports")
    if hi - lo + 1 > MAX_PORT_SPAN:
        raise NetworkError(422, "port_span", f"at most {MAX_PORT_SPAN} ports", "ports")
    hit = [p for p in net.reserved_ports if lo <= p <= hi]
    if hit:
        raise NetworkError(422, "ports_reserved", f"port {hit[0]} is reserved; choose a range without it", "ports",
                           reserved=hit)
    return lo, hi


def check_on_host(plan: Plan, host: dict) -> None:
    """A LAN bind must be an address the helper detected on this machine (catches placeholders) and usable."""
    if plan.mode != "lan":
        return
    row = next((a for a in addresses(host) if a["address"] == plan.bind), None)
    if row is None:
        raise NetworkError(422, "bind_not_detected", f"{plan.bind} is not one of this machine's addresses", "bind")
    if not row["usable"]:
        raise NetworkError(422, "bind_not_usable", f"{plan.bind} is a {row['kind'].replace('_', '-')} address; "
                           "Home Assistant can't reach it", "bind", reason=row["reason"])


def outside_range(listeners: list[dict], plan: Plan) -> list[str]:
    """Enabled listeners whose port would be outside the new range (they would stop working)."""
    return [r["id"] for r in listeners if r.get("enabled") and not plan.port_from <= r["port"] <= plan.port_to]


# ---------------------------------------------------------------- views
def addresses(host: dict) -> list[dict]:
    """host.json `interfaces` -> [{address, iface, kind, usable, reason, recommended}], one row per address.

    `reason` is the kind for a greyed row (docker | vpn | link_local), else null. One usable row is
    `recommended`: the one on the default route, else the first ethernet/Wi-Fi address."""
    raw = host.get("interfaces") if isinstance(host.get("interfaces"), list) else []
    rows, seen = [], set()
    for r in raw:
        if not isinstance(r, dict):
            continue
        addr = strict_ipv4(r.get("address"))
        if addr is None or str(addr) in seen or not unicast(addr):
            continue
        seen.add(str(addr))
        kind = r.get("kind") if r.get("kind") in KINDS else "other"
        usable = kind not in UNUSABLE
        iface = r.get("iface") if isinstance(r.get("iface"), str) else ""
        rows.append({"address": str(addr), "iface": iface[:32], "kind": kind, "usable": usable,
                     "reason": None if usable else kind, "recommended": False, "_default": r.get("default") is True})
    pick = next((r for r in rows if r["usable"] and r["_default"]), None) or \
        next((r for k in PREFERRED for r in rows if r["usable"] and r["kind"] == k), None)
    if pick is not None:
        pick["recommended"] = True
    for r in rows:
        r.pop("_default")
    return rows


def desired(host: dict) -> dict | None:
    """What .env asks for (host.json `wyoming_env`), with compose's defaults; None when the helper didn't say."""
    env = host.get("wyoming_env")
    if not isinstance(env, dict):
        return None
    ports = parse_ports(env.get("ports")) or DEFAULT_PORTS
    bind = env.get("bind") if isinstance(env.get("bind"), str) and env.get("bind") else LOCAL_BIND
    return {"published": env.get("override") is True, "bind": bind, "ports": tuple(ports)}


def running(net: NetConfig) -> dict:
    return {"published": net.published, "bind": net.bind, "ports": (net.port_from, net.port_to)}


def restart_needed(net: NetConfig, host: dict) -> bool:
    want, now = desired(host), running(net)
    if want is None:
        return False
    if want["published"] != now["published"]:
        return True
    return want["published"] and (want["bind"], want["ports"]) != (now["bind"], now["ports"])


def same_as_running(plan: Plan, net: NetConfig, host: dict) -> bool:
    """The request changes nothing: the app already publishes this range on this bind and .env agrees."""
    now = running(net)
    if not (now["published"] and now["bind"] == plan.bind and now["ports"] == (plan.port_from, plan.port_to)):
        return False
    want = desired(host)
    return want is None or want == now


def state(net: NetConfig, host: dict, action: dict | None, pending: dict | None) -> str:
    if action and action.get("action") == "wyoming_network" and action.get("status") in ACTIVE:
        return "applying"
    if pending:
        return "pending"
    if restart_needed(net, host):
        return "restart_needed"
    if not net.published:
        return "unpublished"
    return "local" if net.loopback_bind else "lan"


def pending_view(p) -> dict | None:
    if not isinstance(p, dict) or p.get("mode") not in MODES or strict_ipv4(p.get("bind")) is None:
        return None
    ports = p.get("ports") if isinstance(p.get("ports"), dict) else None
    if ports is None or not all(isinstance(ports.get(k), int) for k in ("from", "to")):
        return None
    blocked = p.get("blocked") if isinstance(p.get("blocked"), dict) else None
    if blocked is not None:
        blocked = {"code": str(blocked.get("code")), "ids": [str(i) for i in blocked.get("ids") or []]}
    return {"mode": p["mode"], "bind": p["bind"], "ports": {"from": ports["from"], "to": ports["to"]},
            "since": p.get("since"), "blocked": blocked}


def default_ports() -> dict:
    return {"from": DEFAULT_PORTS[0], "to": DEFAULT_PORTS[1]}
