"""Item 6: Whisper Dictate on another machine (docs/API-CONTRACT.md "P8.1 — Remote server for Whisper Dictate").

Two parts, both small and in memory:

* `PairingStore` — the pairing codes. The console makes a code (`POST /api/dictate/pairings`), the dictation app
  trades it for its own `wak_` key (`POST /v1/dictate/pair`), like the #50 worker pairing. A code is the #50
  alphabet (`KITE-7M42`), good for 10 minutes, used once, held in memory only and never logged. Wrong codes cost
  the caller's address (30 a minute; 300 a minute across all addresses;
  the 2048 most recently seen addresses remembered) and **never** the console's password lockout.
* `state()` — the one read route that replaces the six `/api` reads a `wak_` key can never open. Cached values
  only: no worker, LM Studio or network call on the request path.

Neither a code nor a key is ever logged: ids, key ids and device names only.
"""
import hmac
import logging
import re
import threading
import time
import unicodedata
from collections import OrderedDict, deque
from dataclasses import dataclass

from . import __version__
from .auth import is_loopback, request_key_id
from .health import HealthMonitor
from .ids import ulid
from .worker_setup import _clean, _iso, new_code
from .workers import is_cloud

log = logging.getLogger(__name__)

CODE_TTL_S = 10 * 60
CODE_RE = re.compile(r"^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$")


def normalise_code(raw) -> str:
    """Typed text -> `ABCD-EFG2` shape: whitespace out, any Unicode dash (a smart-dash en dash, minus sign...) or
    none at all accepted, upper case. Anything else is left for CODE_RE to refuse."""
    if not isinstance(raw, str):
        return ""
    chars = "".join(ch for ch in raw.upper() if not ch.isspace() and ch != "\u2212" and unicodedata.category(ch) != "Pd")
    return f"{chars[:4]}-{chars[4:]}" if len(chars) == 8 else chars


CLIENT_RE = re.compile(r"^[a-z]{1,16}/[A-Za-z0-9._+-]{1,32}$")
PAIR_LIMIT = 30
PAIR_WINDOW_S = 60
PAIR_TRACKED_MAX = 2048
PAIR_GLOBAL_LIMIT = 300          # attempts a minute across ALL addresses (a spread-out guess flood gets 429 too)
MAX_PAIRINGS = 5
MAX_LABEL = 80
MAX_DEVICE = 64
KEY_PREFIX = "Whisper Dictate — "
KEY_NAME_MAX = 64
FINISHED_KEEP_S = 6 * 3600
NOTE_PLAIN_HTTP = ("This address is not encrypted: the key travels across your network in the clear. Fine on a home "
                   "network you trust; use `make tls` (https) otherwise.")


class PairError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Pairing:
    id: str
    code: str
    label: str
    created: float
    expires_at: float
    cancelled: bool = False
    claimed: bool = False            # a device holds the code right now (the key is being made)
    used: bool = False               # the code was traded for a key
    device: str | None = None
    key_id: str | None = None


def clean_device(raw) -> str:
    """The device name from the app: control characters out, spaces collapsed, 1..64 characters (else 422)."""
    if not isinstance(raw, str):
        raise PairError(422, "bad_device", "device.name must be text")
    # control characters (and other invisible "C" categories) are dropped; line breaks and tabs become a space
    kept = "".join(" " if ch in "\t\n\r" else ch for ch in raw if ch in "\t\n\r" or unicodedata.category(ch)[0] != "C")
    name = " ".join(kept.split())
    if not name or len(name) > MAX_DEVICE:
        raise PairError(422, "bad_device", f"device.name must be 1 to {MAX_DEVICE} characters")
    return name


def check_client(raw) -> str:
    if not isinstance(raw, str) or not CLIENT_RE.match(raw):
        raise PairError(422, "bad_device", "device.client must look like mac/0.2.0")
    return raw


def key_name(device: str) -> str:
    """`Whisper Dictate — <device>`, cut so the whole name stays within the key-name limit."""
    return (KEY_PREFIX + device)[:KEY_NAME_MAX].rstrip()


class PairingStore:
    def __init__(self, services, clock=time.time):
        self.svc = services
        self.clock = clock
        self._items: dict[str, Pairing] = {}
        self._hits: OrderedDict[str, deque] = OrderedDict()      # least recently used first
        self._all: deque = deque()                                # every counted attempt, for the global cap
        self._lock = threading.RLock()                            # status() is called with it held

    # --- the console side --------------------------------------------------------------------------------------
    def create(self, label: str | None) -> Pairing:
        now = self.clock()
        with self._lock:
            self._prune(now)
            code = new_code()
            while any(p.code == code for p in self._items.values()):
                code = new_code()
            p = Pairing(id=ulid(), code=code, label=_clean(label, MAX_LABEL), created=now, expires_at=now + CODE_TTL_S)
            self._items[p.id] = p
        log.info("dictate pairing %s created (expires in %d min)", p.id, CODE_TTL_S // 60)
        return p

    def get(self, pid: str) -> Pairing | None:
        with self._lock:
            return self._items.get(pid)

    def cancel(self, pid: str) -> Pairing | None:
        """Cancel a pairing. A pairing a device has already claimed (its key is being made) or finished is left
        as it is and its view returned: "cancelled" must never be shown while a key gets issued."""
        with self._lock:
            p = self._items.get(pid)
            if p is None:
                return None
            if p.used or p.claimed:
                return p
            p.cancelled = True
        log.info("dictate pairing %s cancelled", pid)
        return p

    def status(self, p: Pairing) -> str:
        with self._lock:
            if p.used:
                return "paired"
            if p.cancelled:
                return "cancelled"
            if self.clock() >= p.expires_at and not p.claimed:     # a claimed code is "waiting" until its key exists
                return "expired"
            return "waiting"

    def view(self, p: Pairing) -> dict:
        with self._lock:
            device = {"name": p.device, "key_id": p.key_id} if p.used else None
            return {"id": p.id, "status": self.status(p), "expires_at": _iso(p.expires_at), "device": device}

    def _prune(self, now: float) -> None:
        """Bounded memory: long-finished entries go; at the cap the oldest finished one (else the oldest) goes."""
        for pid, p in list(self._items.items()):
            if now > p.expires_at + FINISHED_KEEP_S:
                del self._items[pid]
        while len(self._items) >= MAX_PAIRINGS:
            oldest = min(self._items.values(), key=lambda x: (self.status(x) == "waiting", x.created))
            del self._items[oldest.id]
            log.info("dictate pairing %s dropped (at most %d are kept)", oldest.id, MAX_PAIRINGS)

    # --- the device side ---------------------------------------------------------------------------------------
    def note_hit(self, address: str) -> bool:
        """Limits on code attempts: False = this caller must wait (429). 30 a minute per address and 300 a minute
        across all addresses. The per-address table keeps the most recently used addresses (LRU), so a scan of
        fresh addresses can't push a busy caller's counter out."""
        now = self.clock()
        with self._lock:
            while self._all and now - self._all[0] > PAIR_WINDOW_S:
                self._all.popleft()
            if len(self._all) >= PAIR_GLOBAL_LIMIT:
                return False
            q = self._hits.get(address)
            if q is None:
                q = self._hits[address] = deque()
            else:
                self._hits.move_to_end(address)
            while q and now - q[0] > PAIR_WINDOW_S:
                q.popleft()
            if len(q) >= PAIR_LIMIT:
                return False
            q.append(now)
            self._all.append(now)
            while len(self._hits) > PAIR_TRACKED_MAX:
                self._hits.popitem(last=False)
            return True

    def claim(self, code) -> Pairing:
        """Take the pairing a code belongs to. 401 bad_code (unknown, wrong shape, expired, cancelled), 409
        code_used. The caller finishes it with `done()` or gives it back with `release()`."""
        text = normalise_code(code)
        now = self.clock()
        with self._lock:
            match = None
            if CODE_RE.match(text):
                for p in self._items.values():
                    if hmac.compare_digest(p.code.encode(), text.encode()):
                        match = p
                        break
            if match is None or match.cancelled or now >= match.expires_at:
                raise PairError(401, "bad_code", "that pairing code is not valid; make a new one in the console")
            if match.used or match.claimed:
                raise PairError(409, "code_used", "that pairing code has already been used")
            match.claimed = True
            return match

    def release(self, p: Pairing) -> None:
        with self._lock:
            p.claimed = False

    def done(self, p: Pairing, device: str, key_id: str) -> None:
        with self._lock:
            p.used, p.claimed, p.device, p.key_id = True, False, device, key_id
        log.info("dictate pairing %s paired (key %s, device %s)", p.id, key_id, device)

    def pair(self, code, device: str, client: str) -> tuple[dict, str]:
        """Trade a code for a `v1` key. Returns (the key's row, the secret). The code is spent only when the key
        exists: a refused key (409 too_many_keys) leaves it valid for another try."""
        p = self.claim(code)
        try:
            item, key = self.svc.api_keys.create(key_name(device), ["v1"], paired={"device": device, "client": client})
        except Exception:
            self.release(p)
            raise
        self.done(p, device, item["id"])
        return item, key


# --- the state read ---------------------------------------------------------------------------------------------
def auth_block(request) -> dict:
    """Who opened this request and whether it may change console settings (see the contract)."""
    svc = request.app.state.services
    state = request.scope.get("state") or {}
    key_id = request_key_id(request)
    info = svc.api_keys.info(key_id) if key_id else None
    peer = (request.scope.get("client") or ("", 0))[0]
    if info is not None:
        via, key = "key", {"id": info["id"], "name": info["name"], "prefix": info["prefix"]}
    elif state.get("access_authed"):
        via, key = "password", None
    elif is_loopback(peer):
        via, key = "loopback", None
    else:
        via, key = "open", None
    can_change = via != "key" or not svc.auth.password_set
    return {"via": via, "key": key, "can_change_settings": can_change}


def _default_worker(svc) -> dict | None:
    """`job_default_worker` as `{name, cloud}` (the Mac's call pill says where a call will go); None = the local default."""
    r = svc.workers.row(svc.db.get_setting("job_default_worker"))
    return {"name": r["name"], "cloud": bool(is_cloud(r))} if r is not None and r["enabled"] else None


def state(request) -> dict:
    svc = request.app.state.services
    health = svc.health
    last = health.last if health.online else {}
    vocab = svc.vocabulary.summary()
    return {
        "app": {"name": "Whisper ASR", "version": __version__},
        "auth": auth_block(request),
        "worker": {"online": bool(health.online), "model": (health.last or {}).get("model") if health.online else None,
                   "loaded_model": HealthMonitor._loaded_model(last) if health.online else None},
        "vocabulary": {"on": vocab["on"], "budget": vocab["budget"],
                       "terms": [{"term": t["term"], "enabled": bool(t.get("enabled", True))} for t in vocab["terms"]]},
        "text_model": svc.text_models.state(),
        "gpu_share": {"policy": svc.gpu_share.policy()},
        "assistant": {"enabled": bool(svc.assistant.settings().get("enabled", True))},
        "preview": {"enabled": bool(svc.dictation_preview.enabled())},
        "history": {"enabled": bool(svc.dictations.keep())},
        "jobs": {"default_worker": _default_worker(svc)},
    }
