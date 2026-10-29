"""Smart GPU sharing (docs/GPU-SHARING-PLAN.md §3): one base that decides, from live memory numbers, whether the
next task fits next to what is already resident — and if not, what may be unloaded to make room.

A **memory domain** is one physical memory pool holding a worker's Whisper and an LM Studio server's models (the
laptop's 8 GB card with its CUDA worker and LM Studio; the Mac's unified memory with the native worker and the
Mac's LM Studio). When the two are on different machines nothing we unload helps the other, so the policy does
nothing and says why.

The owner's policy (`gpu_share_policy`): **off** (unload nothing; #54 still loads and unloads *our* LM Studio
instance), **smart** (default: only when the next task does not fit, free in order our Whisper → idle LM Studio
instances we loaded → idle instances on the may-unload list), **always** (before a text task: release every
Whisper model, which is the old `unload_whisper: true`).

Guards, in every policy: an LM Studio instance this app is talking to (`in_flight > 0`) is never evicted; an
instance loaded by someone else is never evicted unless its model is on `gpu_share_may_unload` (empty by default
— LM Studio publishes no "generating" state, GS-0); a model another task has **claimed** is never evicted; Smart
never evicts what was loaded less than `gpu_share_min_resident_sec` ago (anti-thrash). One `asyncio.Lock` per
domain covers decide → unload → wait for memory → load, never the whole task.

`plan()` is a pure function (table-tested without I/O); `GpuShare` reads the snapshot, runs the plan, waits for
the memory to come back, learns footprints and keeps the last 50 decisions in memory (no text content).

`unload_whisper` is migrated, not dropped: true → always, false → off, unset → smart, once, on the first read.
For one release both keys are written together, so `PUT /api/textmodel {unload_whisper}` and older builds keep
working (`always` ⇄ true, `off` ⇄ false, `smart` ⇄ null).
"""
import asyncio
import contextlib
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .ids import now_iso
from .lmstudio import LmStudioClient, LmStudioError, LmStudioUnsupported, api_root, is_loaded, loaded_instances, netloc
from .worker_client import WorkerBusy

log = logging.getLogger(__name__)

POLICIES = ("off", "smart", "always")
DEFAULT_POLICY = "smart"
MARGIN_DEFAULT_MB, MARGIN_MAX_MB = 600, 4096
MIN_RESIDENT_DEFAULT_SEC, MIN_RESIDENT_MAX_SEC = 10, 120
MAY_UNLOAD_MAX, MODEL_KEY_MAX = 50, 200
EVENTS_MAX = 50
FOOTPRINTS_MAX = 20
POLL_SEC, POLL_MAX_SEC = 0.5, 5.0
LEARN_MIN_LOAD_SEC = 3.0                    # nvidia-smi is cached 3 s in the worker: a faster load reads stale
LEARN_MIN_SHARE = 0.7                       # a learned footprint is never below 70 % of the estimate          # after an unload: re-read free VRAM until the need fits (CUDA frees async)
# Unified memory (a Mac): Metal's recommended working set is about 3/4 of RAM; `free_mem_mb()` is unreadable on
# macOS (GS-0), so the budget is that share minus what Whisper and LM Studio hold — an estimate, never raw pages.
UNIFIED_BUDGET = 0.75
WHISPER_OVERHEAD_MB = {"vram": 900, "unified": 300}   # CUDA context vs MLX: on top of the weights
KV_SMALL_MB, KV_LARGE_MB, KV_SMALL_CTX = 512, 1024, 8192
DEFAULT_CTX = 4096                          # LM Studio's own default load context when we ask for none
TEXT_FACTOR = 1.10                          # weights on disk → resident (runtime buffers)
# "This machine" as the app container sees it. The compose gateway is added at runtime (Linux, /proc/net/route).
LOCAL_HOSTS = {"host.docker.internal", "gateway.docker.internal", "host-gateway", "127.0.0.1", "localhost", "::1"}
WORKER_KEYS = ("auto", "none")
_ABSENT = object()                          # "no row" from read_setting (a stored null is a value)


# ---------------------------------------------------------------- the data the pure plan works on
@dataclass(frozen=True)
class Domain:
    key: str
    worker_id: str | None
    worker_name: str | None
    lm_base_url: str | None
    shared: bool
    why: str

    def public(self) -> dict:
        return {"worker_id": self.worker_id, "worker_name": self.worker_name, "lm_base_url": self.lm_base_url,
                "lm_host": netloc(self.lm_base_url) if self.lm_base_url else None, "shared": self.shared,
                "why": self.why}


@dataclass
class Whisper:
    id: str
    mb: int | None
    name: str | None = None
    loaded_at: float = 0.0
    blanket: bool = False          # a worker that names no resident model: `POST /unload` frees all of them
    maybe: bool = False            # …and says nothing is loaded: only Always asks (the old switch's behaviour)
    reload_ms: int | None = None


@dataclass
class LmInstance:
    key: str
    instance_id: str
    mb: int | None
    ours: bool = False
    in_flight: int = 0
    loaded_at: float = 0.0


@dataclass
class MemorySnapshot:
    kind: str | None               # vram | unified | None
    total_mb: int | None
    free_mb: int | None
    at: float
    whisper: list[Whisper] = field(default_factory=list)
    lm: list[LmInstance] = field(default_factory=list)
    worker_busy: bool = False
    lm_rows: list[dict] | None = None   # LM Studio's own list, reused by #54 so it is read once per decision
    lm_error: Exception | None = None


@dataclass(frozen=True)
class Need:
    kind: str                      # text | speech
    model: str
    mb: int | None
    resident: bool = False


@dataclass(frozen=True)
class Unload:
    target: str                    # whisper | lm
    model: str
    mb: int | None
    who: str                       # ours | lmstudio
    instance_id: str | None = None
    blanket: bool = False
    name: str | None = None
    reload_ms: int | None = None


@dataclass
class Plan:
    actions: list[Unload]
    fits: bool | None
    outcome: str
    reason: str
    kept: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- pure helpers
def check_policy(value) -> str:
    if value not in POLICIES:
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}")
    return value


def policy_from_legacy(unload) -> str:
    """`unload_whisper` → policy: true → always, false → off, anything else (unset/null) → smart."""
    if isinstance(unload, int) and not isinstance(unload, bool) and unload in (0, 1):
        unload = bool(unload)
    return "always" if unload is True else "off" if unload is False else "smart"


def legacy_from_policy(policy: str) -> bool | None:
    """The alias the old key keeps for one release: always ⇄ true, off ⇄ false, smart ⇄ null."""
    return {"always": True, "off": False}.get(policy)


def estimate_text_mb(size_bytes, ctx: int | None = None) -> int | None:
    """An LM Studio model's resident size before we have measured it: weights × 1.10 plus the KV cache
    (0.5 GB up to 8K context, 1 GB above)."""
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, (int, float)) or size_bytes <= 0:
        return None
    kv = KV_SMALL_MB if (ctx or DEFAULT_CTX) <= KV_SMALL_CTX else KV_LARGE_MB
    return int(size_bytes / 2**20 * TEXT_FACTOR) + kv


def _num(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def whisper_mb(row: dict | None, kind: str | None) -> int | None:
    """A Whisper model's footprint: the worker's own `need_mb` when it publishes it, else weights + overhead."""
    row = row or {}
    need = _num(row.get("need_mb"))
    if need:
        return need
    size = _num(row.get("size_bytes"))
    return int(size / 2**20) + WHISPER_OVERHEAD_MB.get(kind or "vram", 900) if size else None


def _candidates(snap: MemorySnapshot, need: Need, allow: set[str]) -> list[tuple[Unload, object]]:
    """Everything that could be unloaded for `need`, in the plan's order, each with the object it came from."""
    out: list[tuple[Unload, object]] = []
    if need.kind == "text":
        for w in snap.whisper:
            out.append((Unload("whisper", w.id, w.mb, "ours", blanket=w.blanket, name=w.name,
                               reload_ms=w.reload_ms), w))
    lm = [i for i in snap.lm if not (need.kind == "text" and i.key == need.model)]
    for inst in sorted(lm, key=lambda i: not i.ours):          # ours first, then the owner's allowlisted ones
        out.append((Unload("lm", inst.key, inst.mb, "ours" if inst.ours else "lmstudio",
                           instance_id=inst.instance_id), inst))
    return out


def _why_kept(src, unload: Unload, *, policy: str, snap: MemorySnapshot, allow: set[str],
              claims: set[tuple[str, str]], now: float, min_resident_sec: float) -> str | None:
    """None when this one may go; otherwise the reason it stays (the event's `kept:` words)."""
    if unload.target == "whisper":
        if ("whisper", unload.model) in claims:
            return "claimed"
        if snap.worker_busy:
            return "worker-busy"
        if policy == "smart" and src.maybe:
            return "not-loaded"
    else:
        if src.in_flight > 0:
            return "answering"
        if ("lm", unload.model) in claims:
            return "claimed"
        if not src.ours and unload.model not in allow:
            return "not-allowed"
    if policy == "smart" and min_resident_sec > 0 and src.loaded_at and now - src.loaded_at < min_resident_sec:
        return "recent"
    return None


KEPT_OUTCOME = {"answering": "kept:answering", "not-allowed": "kept:not-allowed", "worker-busy": "kept:worker-busy"}


def plan(snap: MemorySnapshot, need: Need, policy: str, *, allow=(), claims=(), now: float,
         margin_mb: int = MARGIN_DEFAULT_MB, min_resident_sec: float = MIN_RESIDENT_DEFAULT_SEC) -> Plan:
    """What to unload before `need` runs. Pure: no I/O, no clock — every rule of §3.2–3.4 lives here.

    Text tasks free our Whisper first (cheapest to reload), then idle LM Studio instances we loaded, then idle
    allowlisted ones; speech tasks only the LM Studio part. Never evicted: an instance with a request in flight,
    a foreign instance whose model is not allowlisted, anything claimed, and (Smart only) anything loaded less
    than `min_resident_sec` ago. A task that still does not fit goes ahead anyway (`fits: False`): LM Studio
    offloads to the CPU, and the worker's own 507 is the honest speech failure — never a guess here."""
    allow, claims = set(allow or ()), set(claims or ())
    if policy == "off":
        return Plan([], None, "off", "GPU sharing is off")
    if need.resident:
        return Plan([], True, "fit", f"{need.model} is already loaded")
    eligible, kept = [], []
    for unload, src in _candidates(snap, need, allow):
        why = _why_kept(src, unload, policy=policy, snap=snap, allow=allow, claims=claims, now=now,
                        min_resident_sec=min_resident_sec)
        if why is None:
            eligible.append(unload)
        elif why != "not-loaded":
            kept.append({"target": unload.target, "model": unload.model, "who": unload.who, "why": why})
    known = snap.free_mb is not None
    if policy == "always":
        # before a text task: every Whisper model (the old switch); before a speech task: the LM Studio part
        target = "whisper" if need.kind == "text" else "lm"
        actions = [u for u in eligible if u.target == target]
        kept = [k for k in kept if k["target"] == target]
        freed = sum(u.mb or 0 for u in actions)
        fits = (snap.free_mb + freed - margin_mb >= need.mb) if known and need.mb is not None else None
        outcome = "freed" if actions else _kept_outcome(kept, "fit")
        return Plan(actions, fits, outcome, "Always swap", kept)
    # smart
    if not known or need.mb is None:
        if need.kind == "text" and not known and need.mb is not None:
            # unknown memory: only our own Whisper may go (cheap to reload) — never an LM Studio model on a guess
            actions = [u for u in eligible if u.target == "whisper"]
            return Plan(actions, None, "unknown-memory", "free memory unknown — Smart frees only Whisper", kept)
        return Plan([], None, "unknown-memory",
                    "free memory unknown" if not known else f"the size of {need.model} is unknown", kept)
    room = snap.free_mb - margin_mb
    if room >= need.mb:
        return Plan([], True, "fit", f"{need.model} fits ({snap.free_mb} MB free, {need.mb} MB needed)")
    actions = []
    for u in eligible:
        if room >= need.mb:
            break
        actions.append(u)
        room += u.mb or 0
    fits = room >= need.mb
    if fits:
        return Plan(actions, True, "freed", f"freed {len(actions)} model(s) for {need.model}", kept)
    outcome = "didnt-fit" if actions else _kept_outcome(kept, "didnt-fit")
    return Plan(actions, False, outcome, f"{need.model} does not fit even after every allowed unload", kept)


def _kept_outcome(kept: list[dict], default: str) -> str:
    for why in ("answering", "not-allowed", "worker-busy"):
        if any(k["why"] == why for k in kept):
            return KEPT_OUTCOME[why]
    return default


def text_need(snap: MemorySnapshot, model: str, footprint: int | None = None) -> Need:
    """What a text task needs: nothing when LM Studio already has the model, else the learned footprint or the
    size estimate (None when LM Studio does not list it — then nothing is decided)."""
    row = next((r for r in snap.lm_rows or [] if r.get("key") == model), None)
    if row is not None and is_loaded(row):
        return Need("text", model, 0, resident=True)
    # GS-0: a load without `context_length` uses the model's own saved context in LM Studio (the Mac's gemma loaded
    # at 262144), so the KV tier is costed at the model's maximum — the conservative side of an estimate
    ctx = _num((row or {}).get("max_context_length"))
    mb = footprint if footprint else estimate_text_mb((row or {}).get("size_bytes"), ctx)
    return Need("text", model, mb)


def build_snapshot(health: dict | None, rows: list[dict] | None, *, now: float, ours: set[str],
                   in_flight, footprint, seen) -> MemorySnapshot:
    """The memory picture from one worker `/health` and one LM Studio list (pure; `in_flight(key)`,
    `footprint(key, ctx)` and `seen(kind, id)` are lookups)."""
    h = health or {}
    kind = h.get("mem_kind")
    if _num(h.get("vram_free_mb")) is not None:
        kind = "vram"
    elif kind not in ("vram", "unified"):
        kind = "unified" if h.get("backend") == "mlx" else None
    total_mb = (_num(h.get("total_mem_bytes")) or 0) >> 20 or None
    active_mb = (_num(h.get("active_mem_bytes")) or 0) >> 20
    rows_by_id = {m["id"]: m for m in h.get("models") or [] if isinstance(m, dict) and isinstance(m.get("id"), str)}
    whisper: list[Whisper] = []
    loaded = h.get("loaded_models")
    if isinstance(loaded, list):
        for mid in loaded:
            if isinstance(mid, str) and mid:
                row = rows_by_id.get(mid)
                whisper.append(Whisper(mid, whisper_mb(row, kind), name=(row or {}).get("name") or mid,
                                       loaded_at=seen("whisper", mid), reload_ms=_num((row or {}).get("last_load_ms"))))
    elif health:
        # a worker that names no resident model (an older native build, the test fake): one blanket entry, freed
        # with `POST /unload`; when it says nothing is loaded only Always asks — exactly the old switch
        mid = h.get("model_id") or h.get("model") or "whisper"
        whisper.append(Whisper(mid, active_mb or None, name=h.get("model") or mid, loaded_at=seen("whisper", mid),
                               blanket=True, maybe=not h.get("model_loaded")))
    lm: list[LmInstance] = []
    for row in rows or []:
        key = row.get("key")
        if not isinstance(key, str):
            continue
        for inst in loaded_instances(row):
            ctx = _num((inst.get("config") or {}).get("context_length"))
            mb = footprint(key, ctx) or estimate_text_mb(row.get("size_bytes"), ctx)
            lm.append(LmInstance(key, inst["id"], mb, ours=inst["id"] in ours, in_flight=in_flight(key),
                                 loaded_at=seen("lm", inst["id"])))
    free = None
    if kind == "vram":
        free = _num(h.get("vram_free_mb"))
    elif kind == "unified" and total_mb and rows is not None:
        free = max(0, int(total_mb * UNIFIED_BUDGET) - active_mb - sum(i.mb or 0 for i in lm))
    return MemorySnapshot(kind, total_mb, free, now, whisper, lm, worker_busy=bool(h.get("busy")), lm_rows=rows)


def _host(url: str | None) -> str | None:
    try:
        return (urlparse(url or "").hostname or "").lower() or None
    except ValueError:
        return None


def _gateway_ip() -> str | None:
    """The container's default gateway (the compose bridge = the host on Linux), or None off Linux."""
    try:
        with open("/proc/net/route", encoding="ascii") as f:
            for line in f.readlines()[1:]:
                parts = line.split()
                if len(parts) > 2 and parts[1] == "00000000":
                    raw = int(parts[2], 16)
                    return ".".join(str((raw >> s) & 0xFF) for s in (0, 8, 16, 24))
    except (OSError, ValueError):
        pass
    return None


def same_machine(worker_url: str | None, lm_url: str | None, local=frozenset(LOCAL_HOSTS)) -> bool:
    a, b = _host(worker_url), _host(lm_url)
    if not a or not b:
        return False
    return (a in local and b in local) or a == b


def event_line(event: dict) -> str | None:
    """The pill / Last-requests wording (#56i): `freed Whisper Large-v3 · 3.1 GB · 0.6 s`."""
    outcome = event.get("outcome")
    done = [a for a in event.get("actions") or [] if a.get("ok")]
    if outcome == "forced":
        return "force unloaded " + ", ".join(a["model"] for a in done)
    if done:
        parts = []
        for a in done:
            label = f"Whisper {a.get('name') or a['model']}" if a["target"] == "whisper" else a["model"]
            bits = [f"freed {label}"]
            if a.get("gb_freed") is not None:
                bits.append(f"{a['gb_freed']:.1f} GB")
            if a.get("unload_sec") is not None:
                bits.append(f"{a['unload_sec']:.1f} s")
            parts.append(" · ".join(bits))
        return "; ".join(parts)
    return {"kept:answering": "kept: LM Studio was answering",
            "kept:not-allowed": "kept: not on the may-unload list",
            "kept:worker-busy": "kept: Whisper was transcribing",
            "didnt-fit": "didn't fit — ran partly on CPU"}.get(outcome)


class InFlight:
    """This app's own LM Studio requests, keyed by `(api root, model)` — the one exact "is answering" signal."""

    def __init__(self):
        self._n: dict[tuple[str, str], int] = {}

    @staticmethod
    def _key(base_url: str, model: str) -> tuple[str, str]:
        return (api_root(base_url or ""), model or "")

    @contextlib.contextmanager
    def track(self, base_url: str, model: str):
        key = self._key(base_url, model)
        self._n[key] = self._n.get(key, 0) + 1
        try:
            yield
        finally:
            left = self._n.get(key, 1) - 1
            if left > 0:
                self._n[key] = left
            else:
                self._n.pop(key, None)

    def count(self, base_url: str, model: str) -> int:
        return self._n.get(self._key(base_url, model), 0)


class GpuShareError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


@dataclass
class Swap:
    """What one decision hands to the caller (#54's load runs inside it): the event and LM Studio's list."""
    event: dict | None = None
    lm_rows: list[dict] | None = None
    lm_error: Exception | None = None
    loaded_by_us: bool = False


# ---------------------------------------------------------------- the service
class GpuShare:
    def __init__(self, *, read_setting, write_setting, workers, pool, http_transport=None,
                 clock=time.monotonic, sleep=asyncio.sleep, events_max: int = EVENTS_MAX, whisper_in_use=None):
        """`read_setting(key, default)` / `write_setting(key, value)` = the settings table; `workers` = the
        WorkerStore (rows), `pool` = the WorkerPool (`client(row).health()` is the fresh read). `http_transport`
        is LM Studio's transport (tests inject a fake). `attach(text_models)` wires the #54 residency in.

        `whisper_in_use(worker_id) -> bool` (review W2): True while a transcription job runs on that worker (for
        **all** its chunks, also between them, when `/health` says idle) or a live session is open there. Whisper
        is then never evicted — by Smart or Always — as if the worker were busy."""
        self.read_setting, self.write_setting = read_setting, write_setting
        self.workers, self.pool = workers, pool
        self.http_transport = http_transport
        self.clock, self.sleep = clock, sleep
        self.inflight = InFlight()
        self.whisper_in_use = whisper_in_use or (lambda worker_id: False)
        self.text_models = None
        self._events: deque = deque(maxlen=events_max)
        self._locks: dict[str, asyncio.Lock] = {}
        self._claims: dict[tuple[str, str, str], int] = {}
        self._seen: dict[tuple[str, str, str], float] = {}
        # (domain, whisper|lm) already read once: before that, a resident model's age is unknown (0 = "old"),
        # so the first decision after a restart is not blocked by the minimum residency
        self._snapped: set[tuple[str, str]] = set()
        gw = _gateway_ip()
        self._local = frozenset(LOCAL_HOSTS | ({gw} if gw else set()))

    def attach(self, text_models) -> None:
        self.text_models = text_models

    # ------------------------------------------------------------ settings (+ the unload_whisper migration)
    def _read(self, key, default=None):
        try:
            return self.read_setting(key, default)
        except Exception:
            log.warning("gpu share: could not read the %s setting", key, exc_info=True)
            return default

    def policy(self, override: str | None = None) -> str:
        if override in POLICIES:
            return override
        try:
            raw = self.read_setting("gpu_share_policy", _ABSENT)
            legacy = self.read_setting("unload_whisper", None) if raw is _ABSENT else None
        except Exception:
            # review W4: a read that fails must never overwrite the owner's saved policy
            log.warning("gpu share: could not read the policy; using %s for now", DEFAULT_POLICY, exc_info=True)
            return DEFAULT_POLICY
        if raw in POLICIES:
            return raw
        if raw is not _ABSENT:
            log.warning("gpu share: the saved policy %r is not one of %s; using %s", raw, POLICIES, DEFAULT_POLICY)
            return DEFAULT_POLICY
        migrated = policy_from_legacy(legacy)
        try:
            self.write_setting("gpu_share_policy", migrated)
        except Exception:
            log.warning("gpu share: could not save the migrated policy (%s); retrying on the next read", migrated,
                        exc_info=True)
        else:
            log.info("gpu share: unload_whisper migrated to the %s policy", migrated)
        return migrated

    def set_policy(self, policy: str) -> None:
        """Both keys, always together, for one release (the alias)."""
        check_policy(policy)
        self.write_setting("gpu_share_policy", policy)
        self.write_setting("unload_whisper", legacy_from_policy(policy))

    def builtin_unload(self) -> bool | None:
        """The built-in's worker field: off → false, always → true, smart → null (the band decides)."""
        return legacy_from_policy(self.policy())

    def may_unload(self) -> list[str]:
        raw = self._read("gpu_share_may_unload", [])
        return [k for k in raw if isinstance(k, str) and k.strip()][:MAY_UNLOAD_MAX] if isinstance(raw, list) else []

    def _int_setting(self, key: str, default: int, hi: int) -> int:
        v = self._read(key, default)
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else default

    def margin_mb(self) -> int:
        return self._int_setting("gpu_share_margin_mb", MARGIN_DEFAULT_MB, MARGIN_MAX_MB)

    def min_resident_sec(self) -> int:
        return self._int_setting("gpu_share_min_resident_sec", MIN_RESIDENT_DEFAULT_SEC, MIN_RESIDENT_MAX_SEC)

    def worker_setting(self) -> str:
        v = self._read("gpu_share_worker", "auto")
        return v if isinstance(v, str) and v.strip() else "auto"

    def settings(self) -> dict:
        return {"policy": self.policy(), "may_unload": self.may_unload(), "worker": self.worker_setting(),
                "margin_mb": self.margin_mb(), "min_resident_sec": self.min_resident_sec()}

    def update(self, fields: dict) -> None:
        """PUT /api/gpu-share (partial). Every value is checked before anything is written (422 on any bad one)."""
        writes: list[tuple[str, object]] = []
        if fields.get("policy") is not None:
            if fields["policy"] not in POLICIES:
                raise GpuShareError(422, f"policy must be one of {', '.join(POLICIES)}")
            writes.append(("policy", fields["policy"]))
        if fields.get("may_unload") is not None:
            keys = fields["may_unload"]
            if not isinstance(keys, list) or len(keys) > MAY_UNLOAD_MAX or not all(
                    isinstance(k, str) and 0 < len(k.strip()) <= MODEL_KEY_MAX for k in keys):
                raise GpuShareError(422, f"may_unload must be a list of at most {MAY_UNLOAD_MAX} model keys")
            writes.append(("gpu_share_may_unload", list(dict.fromkeys(k.strip() for k in keys))))
        if fields.get("worker") is not None:
            w = fields["worker"]
            if not isinstance(w, str) or not w.strip():
                raise GpuShareError(422, "worker must be auto, none or a worker id")
            w = w.strip()
            if w not in WORKER_KEYS and self.workers.row(w) is None:
                raise GpuShareError(422, f"unknown worker: {w}")
            writes.append(("gpu_share_worker", w))
        for key, hi, name in ((("margin_mb"), MARGIN_MAX_MB, "gpu_share_margin_mb"),
                              (("min_resident_sec"), MIN_RESIDENT_MAX_SEC, "gpu_share_min_resident_sec")):
            if fields.get(key) is not None:
                v = fields[key]
                if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= hi:
                    raise GpuShareError(422, f"{key} must be a whole number from 0 to {hi}")
                writes.append((name, v))
        for key, value in writes:
            if key == "policy":
                self.set_policy(value)
            else:
                self.write_setting(key, value)

    # ------------------------------------------------------------ domain
    def domain_for(self, worker_id: str | None, lm_base_url: str | None) -> Domain | None:
        """The memory domain of (a worker, an LM Studio server): `gpu_share_worker` `auto` = the default worker,
        shared when both hosts are "this machine" or the same host; a worker id = that one, shared by the owner's
        word; `none` = nothing is shared. None when there is no LM Studio address at all."""
        if not lm_base_url:
            return None
        root = api_root(lm_base_url)
        setting = self.worker_setting()
        if setting == "none":
            return Domain(f"none|{root}", None, None, lm_base_url, False, "GPU sharing is set to no worker")
        row = None
        if worker_id:
            row = self.workers.row(worker_id)
        elif setting != "auto":
            row = self.workers.row(setting)
        if row is None:
            row = self.workers.default()
        if row is None:
            return Domain(f"-|{root}", None, None, lm_base_url, False, "no worker is set up")
        explicit = setting not in WORKER_KEYS and setting == row["id"]
        if explicit:
            shared, why = True, "chosen on the card"
        elif same_machine(row["url"], lm_base_url, self._local):
            shared, why = True, "same machine"
        else:
            shared, why = False, "LM Studio is on another machine — nothing to share"
        return Domain(f"{row['id']}|{root}", row["id"], row["name"], lm_base_url, shared, why)

    def _lm_base_url(self) -> str | None:
        tm = self.text_models
        if tm is None:
            return None
        cfg = tm.config()
        if cfg["source"] == "lmstudio":
            return cfg["base_url"]
        return tm.lmstudio_base_url()

    # ------------------------------------------------------------ snapshot
    def _seen_at(self, domain_key: str, kind: str, ident: str, now: float, live: set) -> float:
        """When this model was first seen resident — `now` only if an earlier read of the domain had not seen it."""
        k = (domain_key, kind, ident)
        live.add(k)
        return self._seen.setdefault(k, now if (domain_key, kind) in self._snapped else 0.0)

    def _forget_seen(self, domain_key: str, kind: str, ident: str) -> None:
        """An unload we made happened: a reload of the same model (before the next read even notices the gap) is
        a **new** resident, so its age starts again at the next read (review W1)."""
        self._seen.pop((domain_key, kind, ident), None)

    def _ours(self) -> set[str]:
        return self.text_models.our_instances() if self.text_models is not None else set()

    async def _health(self, domain: Domain) -> dict | None:
        row = self.workers.row(domain.worker_id) if domain.worker_id else None
        if row is None:
            return None
        try:
            h = await self.pool.client(row).health()
        except Exception as e:                       # an offline worker is "nothing known", never a failure
            log.info("gpu share: the worker's /health did not answer (%s: %s)", type(e).__name__, e)
            return None
        return h if isinstance(h, dict) else None

    async def snapshot(self, domain: Domain, *, read_lm: bool = True) -> MemorySnapshot:
        """A fresh picture: the worker's own `/health` (never the pool's cached probe) and LM Studio's list."""
        health = await self._health(domain)
        rows, err = None, None
        if read_lm and domain.lm_base_url:
            try:
                rows = await self._lm(domain.lm_base_url).list_models()
            except LmStudioError as e:
                err = e
        now = self.clock()
        live: set = set()
        snap = build_snapshot(
            health, rows, now=now, ours=self._ours(),
            in_flight=lambda key: self.inflight.count(domain.lm_base_url, key),
            footprint=lambda key, ctx: self.footprint(domain.key, key),
            seen=lambda kind, ident: self._seen_at(domain.key, kind, ident, now, live))
        try:
            in_use = bool(domain.worker_id and self.whisper_in_use(domain.worker_id))
        except Exception:
            log.warning("gpu share: could not tell whether the worker is transcribing", exc_info=True)
            in_use = True                            # unknown = assume a job could be running: never evict on a guess
        snap.worker_busy = snap.worker_busy or in_use
        read = {"whisper"} if health is not None else set()
        read |= {"lm"} if rows is not None else set()
        for k in [k for k in self._seen if k[0] == domain.key and k[1] in read and k not in live]:
            self._seen.pop(k, None)
        self._snapped |= {(domain.key, kind) for kind in read}
        snap.lm_error = err
        return snap

    def _lm(self, base_url: str) -> LmStudioClient:
        """LM Studio over the text model's own transport once attached (one seam: tests swap it there)."""
        transport = self.text_models.http_transport if self.text_models is not None else self.http_transport
        return LmStudioClient(base_url, transport=transport)

    # ------------------------------------------------------------ claims + locks + in-flight
    def claim(self, domain_key: str, kind: str, model: str) -> tuple:
        k = (domain_key, kind, model)
        self._claims[k] = self._claims.get(k, 0) + 1
        return k

    def release(self, token: tuple | None) -> None:
        if token is None:
            return
        left = self._claims.get(token, 0) - 1
        if left > 0:
            self._claims[token] = left
        else:
            self._claims.pop(token, None)

    def claims_for(self, domain_key: str) -> set[tuple[str, str]]:
        return {(kind, model) for (d, kind, model) in self._claims if d == domain_key}

    def claim_text(self, cfg: dict) -> tuple | None:
        """A text run claims its LM Studio model for as long as it runs, so no other task evicts it."""
        if (cfg or {}).get("source") != "lmstudio" or not cfg.get("model"):
            return None
        domain = self.domain_for(None, cfg.get("base_url"))
        return self.claim(domain.key, "lm", cfg["model"]) if domain is not None else None

    def _lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    def in_flight(self, base_url: str, model: str):
        return self.inflight.track(base_url, model)

    # ------------------------------------------------------------ footprints (learned, per domain + model)
    def _footprints(self) -> list[dict]:
        raw = self._read("gpu_share_footprints", [])
        return [r for r in raw if isinstance(r, dict) and isinstance(r.get("mb"), int)] if isinstance(raw, list) else []

    def footprint(self, domain_key: str, model: str) -> int | None:
        row = next((r for r in self._footprints() if r.get("domain") == domain_key and r.get("model") == model), None)
        return row["mb"] if row else None

    def learn(self, domain_key: str, model: str, mb: int) -> None:
        rows = [r for r in self._footprints() if not (r.get("domain") == domain_key and r.get("model") == model)]
        rows.insert(0, {"domain": domain_key, "model": model, "ctx": None, "mb": int(mb), "at": now_iso()})
        try:
            self.write_setting("gpu_share_footprints", rows[:FOOTPRINTS_MAX])
        except Exception:
            log.warning("gpu share: could not save the learned footprint of %s", model, exc_info=True)

    # ------------------------------------------------------------ the decision for a text task (#54 calls it)
    @contextlib.asynccontextmanager
    async def prepare_text(self, cfg: dict, *, task: str, policy: str | None = None, allow: list[str] | None = None):
        """Decide → unload → wait for the memory, under the domain's lock; the caller's LM Studio load runs
        inside (so it is covered by the same lock), and the exit learns the footprint and records the event."""
        swap = Swap()
        pol = self.policy(policy)
        domain = self.domain_for(None, cfg.get("base_url")) if (cfg or {}).get("source") == "lmstudio" else None
        if domain is None or not domain.shared or pol == "off":
            yield swap
            return
        model = cfg.get("model") or ""
        async with self._lock(domain.key):
            t0 = self.clock()
            snap = await self.snapshot(domain, read_lm=pol == "smart")
            swap.lm_rows, swap.lm_error = snap.lm_rows, snap.lm_error
            need = text_need(snap, model, self.footprint(domain.key, model))
            if pol == "smart" and snap.lm_rows is None:
                # LM Studio did not answer its list: #54 will not load anything, so there is nothing to make room for
                need = Need("text", model, None)
            decided = plan(snap, need, pol, allow=self.may_unload() if allow is None else allow,
                           claims=self.claims_for(domain.key), now=t0, margin_mb=self.margin_mb(),
                           min_resident_sec=self.min_resident_sec())
            actions = await self._execute(domain, decided.actions)
            free_after = await self._wait_for_room(domain, snap, need, actions, self.margin_mb())
            event = self._event(task, domain, pol, need, snap, decided, actions, free_after)
            swap.event = event
            t_load = self.clock()
            try:
                yield swap
            finally:
                if swap.loaded_by_us:
                    event["load_sec"] = round(self.clock() - t_load, 2)
                    if decided.fits is True:
                        await self._learn_after_load(domain, model, free_after, need.mb, event["load_sec"])
                event["sec"] = round(self.clock() - t0, 2)
                self._record(event)

    @contextlib.asynccontextmanager
    async def for_text(self, cfg: dict, *, task: str, policy: str | None = None, allow: list[str] | None = None):
        """One text task as a whole: #54's run scope (claim, decide, load) → the caller's calls → the unload of
        our instance. Yields the GPU event (None when nothing was decided: another source, off, not shared)."""
        token = await self.text_models.begin_run(cfg, task=task, policy=policy, allow=allow)
        try:
            yield (token or {}).get("gpu")
        finally:
            await self.text_models.end_run(token)

    async def _execute(self, domain: Domain, actions: list[Unload]) -> list[dict]:
        """Run the unloads in order; each answers `{ok, freed_mb, unload_sec}` or why it stayed."""
        done = []
        for u in actions:
            t = self.clock()
            res = {"target": u.target, "model": u.model, "name": u.name, "who": u.who, "ok": False,
                   "freed_mb": None, "reload_ms": u.reload_ms}
            try:
                if u.target == "whisper":
                    client = self.pool.client(self.workers.row(domain.worker_id))
                    fn = getattr(client, "unload_model", None)
                    body = await (client.unload() if u.blanket or fn is None else fn(u.model))
                    freed = _num((body or {}).get("freed_mb")) if isinstance(body, dict) else None
                    res.update(ok=True, freed_mb=freed if freed is not None else u.mb)
                    self._forget_seen(domain.key, "whisper", u.model)
                else:
                    await self._lm(domain.lm_base_url).unload_model(u.instance_id)
                    if u.who == "ours" and self.text_models is not None:
                        self.text_models.forget_instance(u.instance_id)
                    res.update(ok=True, freed_mb=u.mb)
                    self._forget_seen(domain.key, "lm", u.instance_id)
            except WorkerBusy:
                res["kept"] = "worker-busy"
            except Exception as e:                   # best effort: the task still runs (CPU offload / 507)
                log.warning("gpu share: could not unload %s (%s: %s)", u.model, type(e).__name__, e)
                res["error"] = f"{type(e).__name__}"
            res["unload_sec"] = round(self.clock() - t, 2)
            done.append(res)
        return done

    async def _wait_for_room(self, domain: Domain, snap: MemorySnapshot, need: Need, done: list[dict],
                             margin_mb: int = 0) -> int | None:
        """CUDA frees VRAM asynchronously and `/health` caches nvidia-smi: re-read every 0.5 s (up to 5 s) until
        the need fits. Unified memory is computed from the sizes, so it needs no wait."""
        freed = sum(a["freed_mb"] or 0 for a in done if a["ok"])
        if snap.free_mb is None:
            return None
        estimate = snap.free_mb + freed
        if snap.kind != "vram" or not any(a["ok"] for a in done) or not need.mb:
            return estimate
        deadline = self.clock() + POLL_MAX_SEC
        free = snap.free_mb
        while True:
            h = await self._health(domain)
            v = _num((h or {}).get("vram_free_mb"))
            if v is not None:
                free = v
            if free - margin_mb >= need.mb or self.clock() >= deadline:
                return free
            await self.sleep(POLL_SEC)

    async def _learn_after_load(self, domain: Domain, model: str, free_before: int | None, estimate: int | None,
                                load_sec: float | None) -> None:
        """Learn a footprint only from a load that fitted on the card (a CPU-offloaded load uses less VRAM than
        the model needs, and would teach a number that is too small), that took long enough for `/health`'s
        3 s nvidia-smi cache to have moved, and never below 70 % of the estimate (review W3)."""
        if free_before is None or load_sec is None or load_sec < LEARN_MIN_LOAD_SEC:
            return
        h = await self._health(domain)
        if _num((h or {}).get("vram_free_mb")) is None:
            return                                    # only a real VRAM reading teaches us anything
        used = free_before - h["vram_free_mb"]
        if used <= 0:
            return
        if estimate:
            used = max(used, int(estimate * LEARN_MIN_SHARE))
        self.learn(domain.key, model, used)

    # ------------------------------------------------------------ events
    def _event(self, task, domain, policy, need, snap, decided, actions, free_after) -> dict:
        outcome = decided.outcome
        if actions and not any(a["ok"] for a in actions) and any(a.get("kept") == "worker-busy" for a in actions):
            outcome = "kept:worker-busy"
        return {"at": now_iso(), "task": task, "domain": {"worker_id": domain.worker_id,
                                                          "lm_host": netloc(domain.lm_base_url)},
                "policy": policy, "need": {"model": need.model, "mb": need.mb, "resident": need.resident},
                "memory": snap.kind, "free_before_mb": snap.free_mb, "free_after_mb": free_after,
                "actions": [{"target": a["target"], "model": a["model"], "name": a["name"], "who": a["who"],
                             "ok": a["ok"], "gb_freed": round(a["freed_mb"] / 1024, 1) if a["freed_mb"] else None,
                             "unload_sec": a["unload_sec"],
                             **({"kept": a["kept"]} if a.get("kept") else {}),
                             **({"error": a["error"]} if a.get("error") else {})} for a in actions],
                "kept": decided.kept, "fits": decided.fits, "load_sec": None,
                "reload_hint_sec": next((round(a["reload_ms"] / 1000, 1) for a in actions
                                         if a["ok"] and a["target"] == "whisper" and a.get("reload_ms")), None),
                "outcome": outcome, "reason": decided.reason}

    def _record(self, event: dict) -> None:
        event["line"] = event_line(event)
        self._events.appendleft(event)
        log.info("gpu share: %s %s → %s (%s)", event["task"], event["need"]["model"], event["outcome"],
                 event["line"] or event["reason"])

    def events(self, limit: int = 20) -> list[dict]:
        return list(self._events)[:max(0, limit)]

    @staticmethod
    def summary(event: dict | None) -> dict | None:
        """The `gpu` block of a clean-up/translate answer: what happened, in the pill's words."""
        if not event:
            return None
        return {"policy": event["policy"], "outcome": event["outcome"], "line": event.get("line"),
                "actions": [{k: a.get(k) for k in ("model", "name", "who", "ok", "gb_freed", "unload_sec")}
                            for a in event["actions"]],
                "free_before_mb": event["free_before_mb"], "free_after_mb": event["free_after_mb"],
                "load_sec": event.get("load_sec")}

    # ------------------------------------------------------------ the card (GET /api/gpu-share, Unload)
    async def state(self) -> dict:
        base_url = self._lm_base_url()
        domain = self.domain_for(None, base_url)
        memory = {"kind": None, "total_mb": None, "free_mb": None}
        if domain is not None and domain.worker_id:
            snap = await self.snapshot(domain)
            memory = {"kind": snap.kind, "total_mb": snap.total_mb, "free_mb": snap.free_mb}
        source = self.text_models.config()["source"] if self.text_models is not None else None
        return {**self.settings(), "source": source, "applies": source in ("lmstudio", "builtin"),
                "domain": domain.public() if domain else None, "memory": memory,
                "footprints": self._footprints(), "events": self.events(EVENTS_MAX)}

    async def lm_models(self) -> list[dict]:
        """The dropdown and the "Loaded in LM Studio now" line: every model, each with its loaded instances."""
        base_url = self._lm_base_url()
        if not base_url:
            raise GpuShareError(409, "No LM Studio address is saved (System → Wording).", "no_lmstudio")
        try:
            rows = await self._lm(base_url).list_models()
        except LmStudioUnsupported as e:
            raise GpuShareError(409, str(e), "lmstudio_too_old") from e
        except LmStudioError as e:
            raise GpuShareError(502, str(e), "lmstudio_unreachable") from e
        domain = self.domain_for(None, base_url)
        ours, now, live = self._ours(), self.clock(), set()
        out = []
        for row in rows:
            key = row.get("key")
            if not isinstance(key, str):
                continue
            loaded = []
            for inst in loaded_instances(row):
                at = self._seen_at(domain.key, "lm", inst["id"], now, live) if domain else now
                loaded.append({"instance_id": inst["id"], "ours": inst["id"] in ours,
                               "in_flight": self.inflight.count(base_url, key),
                               "claimed": bool(domain and ("lm", key) in self.claims_for(domain.key)),
                               # unknown age (resident before our first read): null, never a made-up number
                               "loaded_sec": round(now - at, 1) if at else None})
            out.append({"key": key, "display_name": row.get("display_name"), "type": row.get("type"),
                        "size_bytes": _num(row.get("size_bytes")), "loaded": loaded})
        return out

    async def unload_lm(self, instance_id: str, *, force: bool = False, confirm: bool = False) -> dict:
        """The card's Unload / Force unload. Refused (409 answering) while this app is talking to it or a task has
        claimed it; `force` overrides that and needs `confirm`. The automatic paths never come here."""
        if force and not confirm:
            raise GpuShareError(422, "Force unload needs confirm: true — the reply in progress will stop.",
                                "confirm_required")
        base_url = self._lm_base_url()
        if not base_url:
            raise GpuShareError(409, "No LM Studio address is saved (System → Wording).", "no_lmstudio")
        rows = {r["key"]: r for r in await self.lm_models()}
        hit = next(((key, inst) for key, r in rows.items() for inst in r["loaded"]
                    if inst["instance_id"] == instance_id), None)
        if hit is None:
            raise GpuShareError(404, f"LM Studio has no loaded instance {instance_id!r}.", "not_loaded")
        key, inst = hit
        busy = inst["in_flight"] > 0 or inst["claimed"]
        if busy and not force:
            raise GpuShareError(409, f"LM Studio is answering with {key} — use Force unload to stop it.",
                                "answering")
        domain = self.domain_for(None, base_url)
        size = estimate_text_mb(rows[key]["size_bytes"])
        mb = (self.footprint(domain.key, key) if domain else None) or size
        t = self.clock()
        try:
            await self._lm(base_url).unload_model(instance_id)
        except LmStudioError as e:
            raise GpuShareError(502, str(e), "lmstudio_failed") from e
        if inst["ours"] and self.text_models is not None:
            self.text_models.forget_instance(instance_id)
        if domain is not None:
            self._forget_seen(domain.key, "lm", instance_id)
        sec = round(self.clock() - t, 2)
        outcome = "forced" if busy else "freed"
        event = {"at": now_iso(), "task": "manual",
                 "domain": {"worker_id": domain.worker_id if domain else None, "lm_host": netloc(base_url)},
                 "policy": self.policy(), "need": {"model": key, "mb": None, "resident": True},
                 "memory": None, "free_before_mb": None, "free_after_mb": None,
                 "actions": [{"target": "lm", "model": key, "name": key, "who": "ours" if inst["ours"] else "lmstudio",
                              "ok": True, "gb_freed": round(mb / 1024, 1) if mb else None, "unload_sec": sec}],
                 "kept": [], "fits": None, "load_sec": None, "reload_hint_sec": None, "outcome": outcome,
                 "reason": "forced by the owner" if busy else "unloaded by the owner"}
        if busy:
            log.warning("gpu share: %s force-unloaded by the owner while it was busy", key)
        self._record(event)
        return {"ok": True, "instance_id": instance_id, "model": key, "freed_mb": mb, "sec": sec,
                "forced": busy}
