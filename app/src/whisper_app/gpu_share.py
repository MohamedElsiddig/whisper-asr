"""Smart GPU sharing (docs/plans/GPU-SHARING-PLAN.md §3): one base that decides, from live memory numbers, whether the
next task fits next to what is already resident — and if not, what may be unloaded to make room.

A **memory domain** is one physical memory pool holding a worker's Whisper and an LM Studio server's models (the
laptop's 8 GB card with its CUDA worker and LM Studio; the Mac's unified memory with the native worker and the
Mac's LM Studio). When the two are on different machines nothing we unload helps the other, so the policy does
nothing and says why.

The owner's policy (`gpu_share_policy`): **off** (unload nothing; #54 still loads and unloads *our* LM Studio
instance), **smart** (default: only when the next task does not fit, free in order the worker's idle voice model →
our Whisper → idle LM Studio instances we loaded → idle instances on the may-unload list), **always** (before a text
task: release the idle voice model and every Whisper model, which is the old `unload_whisper: true`).

Guards, in every policy: an LM Studio instance this app is talking to (`in_flight > 0`) is never evicted; an
instance loaded by someone else is never evicted unless its model is on `gpu_share_may_unload` (empty by default
— LM Studio publishes no "generating" state, GS-0); a model another task has **claimed** is never evicted; Smart
never evicts what was loaded less than `gpu_share_min_resident_sec` ago (anti-thrash). One `asyncio.Lock` per
domain covers decide → unload → wait for memory → load, never the whole task.

`gpu_share_may_unload` also takes the single wildcard `"*"` — the owner's "I don't want to specify a model here …
it should auto unload all": it expands to **every model LM Studio has loaded** in the snapshot the decision runs
on (never in the saved list or the API answer, which stay `["*"]`), and the guards above still apply unchanged.

`plan()` is a pure function (table-tested without I/O); `GpuShare` reads the snapshot, runs the plan, waits for
the memory to come back, learns footprints and keeps the last 50 decisions in memory (no text content).

`unload_whisper` is migrated, not dropped: true → always, false → off, unset → smart, once, on the first read.
For one release both keys are written together, so `PUT /api/textmodel {unload_whisper}` and older builds keep
working (`always` ⇄ true, `off` ⇄ false, `smart` ⇄ null).

BUG-7 adds the speech side (`prepare_speech`): before a transcription loads its model, if the worker's own
`need_mb` does not fit next to an LM Studio model (Home Assistant keeps a chat model resident and never unloads
it), the idle instances the plan allows (ours first, then the `gpu_share_may_unload` ones) are unloaded by
instance id — the same decision the clean-up path makes, with the LM Studio part only. The decision is bounded
(never waits on a clean-up's 180 s load) and counts only the **weights** of the Whisper the worker swaps out
itself, never its CUDA overhead. It does not reload what it freed: HA's next request lets LM Studio load the chat
model again.
"""
import asyncio
import contextlib
import logging
import ipaddress
import re
import socket
import time
from collections import deque
from dataclasses import dataclass, field, replace
from urllib.parse import urlparse

from .ids import now_iso
from .models import size_for_worker_id
from .workers import is_cloud
from .lmstudio import LmStudioClient, LmStudioError, LmStudioUnsupported, api_root, is_loaded, loaded_instances, netloc
from .worker_client import WorkerBusy, WorkerTtsError, idle_block

log = logging.getLogger(__name__)

POLICIES = ("off", "smart", "always")
DEFAULT_POLICY = "smart"
MARGIN_DEFAULT_MB, MARGIN_MAX_MB = 600, 4096
MIN_RESIDENT_DEFAULT_SEC, MIN_RESIDENT_MAX_SEC = 10, 120
MAY_UNLOAD_MAX, MODEL_KEY_MAX = 50, 200
WILDCARD = "*"                              # `gpu_share_may_unload: ["*"]` = every model LM Studio has loaded
# Bug batch (Q5): the rule replaces "models we may unload". `idle` (the default): any idle model may go except the
# ones the owner PROTECTS (`gpu_share_protected`); `allow_list`: the old rule, kept for a list the owner wrote by
# hand — only the models on `gpu_share_may_unload` (and ours) may go. Protected beats allowed in both.
RULES = ("idle", "allow_list")
DEFAULT_RULE = "idle"
PROTECTED_MAX = 50
TTS_SWAP_MARGIN_MB = 400                    # W7: the voice model's declared size reads ~230 MB above what it holds
PROXY_LOAD_TTL_SEC = 3600                   # a proxy load nobody released stops counting as ours after an hour
EVENTS_MAX = 50
FOOTPRINTS_MAX = 20
POLL_SEC, POLL_MAX_SEC = 0.5, 5.0
_BACKGROUND: set = set()                    # tasks finishing after their caller's cap ran out (kept referenced)


def _background_done(task) -> None:
    _BACKGROUND.discard(task)
    if not task.cancelled():
        task.exception()                        # retrieved so asyncio never warns; a waiting caller logged it


SHORT_RETRY_MAX_SEC = 8.0                   # BUG-11: a 507's make-room (lock + unloads + wait) stays well under the 20 s utterance deadline
SPEECH_LOCK_TIMEOUT_SEC = 2.0               # a speech decision never waits on a clean-up's load (LOAD_TIMEOUT 180 s)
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
class TtsChild:
    """MI (#64o): the worker's voice model (the LFM3-Audio `llama-server` child) while it is loaded. The worker
    stops an idle one itself before Whisper loads; before a text task the app asks it to (`if_idle`)."""
    id: str
    mb: int | None
    speaking: bool = False
    loaded_at: float = 0.0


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
    tts: TtsChild | None = None         # MI: the worker's loaded voice model (None = not loaded / no TTS)


@dataclass(frozen=True)
class Need:
    kind: str                      # text | speech
    model: str
    mb: int | None
    resident: bool = False


@dataclass(frozen=True)
class Unload:
    target: str                    # whisper | lm | tts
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
    """A Whisper model's footprint: the worker's own `need_mb` when it publishes it (0 included: Parakeet on the
    CPU provider holds RAM, not VRAM), else weights + overhead."""
    row = row or {}
    need = _num(row.get("need_mb"))
    if need is not None:
        return need
    size = _num(row.get("size_bytes")) or size_for_worker_id(row.get("id"))     # SIZES: the app's own figure (#68)
    return int(size / 2**20) + _overhead_mb(kind) if size else None


def _overhead_mb(kind: str | None) -> int:
    """The worker's own overhead on top of the weights: `worker/cuda/modelcache.py` `VRAM_OVERHEAD_MB` (900 MB of
    CUDA context + ctranslate2 workspace) for a card, the native MLX worker's ~300 MB for unified memory."""
    return WHISPER_OVERHEAD_MB.get(kind or "vram", WHISPER_OVERHEAD_MB["vram"])


def whisper_weights_mb(mb: int | None, kind: str | None) -> int:
    """The room a resident Whisper really gives back when the worker swaps it out for another model: its `need_mb`
    minus the worker's overhead for that kind. The CUDA context stays in the process and is not returned to the
    card (BUG-7 review W2: the bug's own numbers were 8,188 − 5,442 = 2,746 MB expected against 2,192 MB
    measured), so counting `need_mb` as freed room makes a borderline speech job believe it fits and then 507."""
    return max(0, mb - _overhead_mb(kind)) if mb else 0


def expand_allow(allow, snap: MemorySnapshot) -> list[str]:
    """The may-unload list as model keys for this snapshot: the wildcard `"*"` becomes every model LM Studio has
    loaded right now (the owner's "it should auto unload all"), so the plan keeps working on concrete keys.

    Only the "owner allows this model" question is widened — `_why_kept`'s guards (answering, claimed, recently
    loaded) are asked first and are untouched. The saved list is never expanded (the API and the card show `["*"]`)."""
    keys = [k for k in allow or () if isinstance(k, str) and k]
    if WILDCARD not in keys:
        return keys
    out = [k for k in keys if k != WILDCARD]
    for key in (inst.key for inst in snap.lm):
        if key not in out:
            out.append(key)
    return out


def _candidates(snap: MemorySnapshot, need: Need, allow: set[str]) -> list[tuple[Unload, object]]:
    """Everything that could be unloaded for `need`, in the plan's order, each with the object it came from."""
    out: list[tuple[Unload, object]] = []
    if need.kind == "text":
        if snap.tts is not None:                                # MI (#64o): the idle voice model goes first
            t = snap.tts
            out.append((Unload("tts", t.id, t.mb, "ours", name="voice model"), t))
        for w in snap.whisper:
            out.append((Unload("whisper", w.id, w.mb, "ours", blanket=w.blanket, name=w.name,
                               reload_ms=w.reload_ms), w))
    lm = [i for i in snap.lm if not (need.kind == "text" and i.key == need.model)]
    for inst in sorted(lm, key=lambda i: not i.ours):          # ours first, then the owner's allowlisted ones
        out.append((Unload("lm", inst.key, inst.mb, "ours" if inst.ours else "lmstudio",
                           instance_id=inst.instance_id), inst))
    return out


def _why_kept(src, unload: Unload, *, policy: str, snap: MemorySnapshot, allow: set[str],
              claims: set[tuple[str, str]], now: float, min_resident_sec: float,
              protected: frozenset | set = frozenset(), idle_rule: bool = False) -> str | None:
    """None when this one may go; otherwise the reason it stays (the event's `kept:` words)."""
    if unload.target == "tts":
        if src.speaking:
            return "speaking"                    # a sentence is never cut off (the worker's lock is the guarantee)
    elif unload.target == "whisper":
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
        if unload.model in protected:
            return "protected"                    # the owner keeps this one, idle or not: even one the proxy loaded
        if not src.ours and not idle_rule and unload.model not in allow:
            return "not-allowed"
    if policy == "smart" and min_resident_sec > 0 and src.loaded_at and now - src.loaded_at < min_resident_sec:
        return "recent"
    return None


KEPT_OUTCOME = {"answering": "kept:answering", "not-allowed": "kept:not-allowed", "worker-busy": "kept:worker-busy",
                "speaking": "kept:speaking", "protected": "kept:protected"}


def plan(snap: MemorySnapshot, need: Need, policy: str, *, allow=(), claims=(), now: float,
         margin_mb: int = MARGIN_DEFAULT_MB, min_resident_sec: float = MIN_RESIDENT_DEFAULT_SEC,
         worker_frees_mb: int = 0, protected=(), idle_rule: bool = False) -> Plan:
    """What to unload before `need` runs. Pure: no I/O, no clock — every rule of §3.2–3.4 lives here.

    Text tasks free the worker's idle voice model first (MI, #64o), then our Whisper (cheap to reload), then
    idle LM Studio instances we loaded, then idle allowlisted ones; speech tasks only the LM Studio part (the
    worker stops its own idle voice model before Whisper loads). Never evicted: a speaking voice model, an
    instance with a request in flight, a foreign instance whose model is not allowlisted, anything claimed, and
    (Smart only) anything loaded less than `min_resident_sec` ago. A task that still does not fit goes ahead anyway (`fits: False`): LM Studio
    offloads to the CPU, and the worker's own 507 is the honest speech failure — never a guess here.

    `worker_frees_mb` is room the **worker itself** makes before it loads (BUG-7: the resident Whisper it swaps
    out for the requested speech model), so a speech task does not evict an LM Studio model when that swap alone
    is enough. Always 0 for a text task: there the plan frees Whisper itself."""
    allow, claims, protected = set(allow or ()), set(claims or ()), set(protected or ())
    idle_rule = idle_rule or WILDCARD in allow          # the wildcard is the old spelling of the idle rule
    if policy == "off":
        return Plan([], None, "off", "GPU sharing is off")
    if need.resident:
        return Plan([], True, "fit", f"{need.model} is already loaded")
    eligible, kept = [], []
    for unload, src in _candidates(snap, need, allow):
        why = _why_kept(src, unload, policy=policy, snap=snap, allow=allow, claims=claims, now=now,
                        min_resident_sec=min_resident_sec, protected=protected, idle_rule=idle_rule)
        if why is None:
            eligible.append(unload)
        elif why != "not-loaded":
            kept.append({"target": unload.target, "model": unload.model, "who": unload.who, "why": why})
    known = snap.free_mb is not None
    if policy == "always":
        # before a text task: the idle voice model and every Whisper model (the old switch); before a speech task:
        # the LM Studio part
        targets = {"tts", "whisper"} if need.kind == "text" else {"lm"}
        actions = [u for u in eligible if u.target in targets]
        kept = [k for k in kept if k["target"] in targets]
        freed = sum(u.mb or 0 for u in actions)
        fits = (snap.free_mb + worker_frees_mb + freed - margin_mb >= need.mb) \
            if known and need.mb is not None else None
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
    room = snap.free_mb + worker_frees_mb - margin_mb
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


# BUG-2 (laptop, 30 Oct): LM Studio refused to load a model. `LOAD_FAILED_HINTS` = any refused load (the note names
# it); `MEMORY_HINTS` = the refusals that mean "no room on the GPU" — only those free Whisper and retry (review W2:
# "model not found" is not helped by an unload). Matched case-insensitively on our error's message.
MEMORY_HINTS = ("failed to allocate", "out of memory", "kv cache", "not enough memory", "insufficient memory",
                "cudamalloc")
LOAD_FAILED_HINTS = ("could not load", "model_load_failed", "failed to load") + MEMORY_HINTS
LOAD_REASON_MAX = 120
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
_LM_AT = re.compile(r"\bLM Studio at \S+\s*", re.I)


def load_failed(message) -> bool:
    """True when a text-model error says LM Studio could not load the model (for any reason)."""
    text = str(message or "").casefold()
    return any(h in text for h in LOAD_FAILED_HINTS)


def memory_failure(message) -> bool:
    """True when the refusal says the model did not fit in memory — the only case where freeing Whisper helps."""
    text = str(message or "").casefold()
    return any(h in text for h in MEMORY_HINTS)


def load_reason(message) -> str:
    """The short, owner-facing reason of a failed load (LM Studio's own detail after "could not load <model>:"),
    one line, bounded, without addresses (review S1: it ends up in `model_note`): never a URL, never "LM Studio at
    <host:port>", never a request we sent (LM Studio's error body is not the prompt)."""
    text = " ".join(str(message or "").split())
    _, sep, detail = text.partition("could not load ")
    if sep:
        _, colon, rest = detail.partition(": ")
        text = rest if colon and rest else text
    elif memory_failure(text):
        text = "out of GPU memory"
    text = _URL.sub("<url>", _LM_AT.sub("LM Studio ", text)).strip()
    return (text[:LOAD_REASON_MAX].rstrip() + "…") if len(text) > LOAD_REASON_MAX else (text or "load failed")


def _really_freed(a: dict) -> bool:
    """An unload that gave memory back: it succeeded, the model was resident (`was_loaded` not False) and the
    worker did not answer `freed_mb: 0`. An unknown size (None) counts — an older worker omits both."""
    return bool(a.get("ok")) and a.get("was_loaded") is not False and a.get("freed_mb") != 0


def _freed_names(actions: list[dict]) -> list[str]:
    """What a refused-load free really released, in the words of its reason: the voice model, Whisper or both."""
    names = []
    for target, name in (("tts", "the voice model"), ("whisper", "Whisper")):
        if any(a["target"] == target and _really_freed(a) for a in actions):
            names.append(name)
    return names


def _kept_outcome(kept: list[dict], default: str) -> str:
    for why in ("answering", "protected", "not-allowed", "worker-busy", "speaking"):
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


PARAKEET_WORKER_ID = "parakeet-tdt-0.6b-v2"
PARAKEET_LONG_MB = 5450          # the CUDA Parakeet's figure for a clip above PARAKEET_LONG_AUDIO_S (worker S1a, measured)
PARAKEET_LONG_AUDIO_S = 120


def _parakeet_mb(row: dict, mb: int | None, audio_s) -> int | None:
    """P11: a Parakeet row's `need_mb` is for a normal clip; a longer one needs the row's `need_mb_long` (fallback:
    the S1a constants). Unknown length, or a row that publishes neither: the plain `need_mb`, exactly as before.

    On the CUDA provider a clip above `long_audio_s` (120 s) is planned with the long figure. On
    `PARAKEET_PROVIDER=auto` (worker S1c) a clip up to `cpu_max_audio_s` runs on the CPU and holds no VRAM, so the
    no VRAM is needed (0), whatever the row's `need_mb` (the card's load figure) says; above it the clip runs on the card, and the long figure applies when the
    row's `need_mb` says nothing about the card (0): the conservative, bigger figure."""
    if not isinstance(audio_s, (int, float)) or isinstance(audio_s, bool) or audio_s <= 0:
        return mb
    long_mb = _num(row.get("need_mb_long")) or PARAKEET_LONG_MB
    cpu_max = _num(row.get("cpu_max_audio_s"))
    if cpu_max is not None:                         # `auto`: the card is only used above the CPU limit
        if audio_s <= cpu_max:
            return 0                                # runs on the CPU: no VRAM, whatever need_mb says (review W1)
        if not mb:
            return long_mb                          # the row says nothing about the card: plan the bigger figure
    if mb and audio_s > (_num(row.get("long_audio_s")) or PARAKEET_LONG_AUDIO_S):
        return max(mb, long_mb)
    return mb


def speech_need(health: dict | None, model_id: str | None, audio_s: float | None = None) -> Need | None:
    """BUG-7: what a transcription needs on that worker, from the worker's own numbers.

    `need_mb` of the model's row is the worker's own figure (CUDA: weights + the CUDA context; native: weights +
    300 MB) — never a table here. `resident` when `/health` already lists the model as loaded (nothing to make
    room for). None when the worker publishes no size for that id (a plain OpenAI-compatible server, or an id it
    does not list), or the row is `present: false` (the worker cannot load it at all — its `need_mb` would be the
    bare overhead, which reads as "it fits"). Nothing is decided then, and nothing is guessed.

    Parakeet's `need_mb` is **audio-dependent** — 3,800 MB for a normal clip, 5,450 MB above 120 s on the CUDA
    provider. Pass `audio_s` and a Parakeet row is planned with its `need_mb_long` for a long clip (`_parakeet_mb`);
    a Whisper row never reads that (its rows carry no such keys)."""
    if not model_id:
        return None
    h = health or {}
    loaded = h.get("loaded_models")
    resident = isinstance(loaded, list) and model_id in loaded
    row = next((m for m in h.get("models") or [] if isinstance(m, dict) and m.get("id") == model_id), None)
    kind = h.get("mem_kind")                       # the same guess build_snapshot makes, for the estimate's overhead
    if kind not in ("vram", "unified"):
        kind = "unified" if h.get("backend") == "mlx" else None
    mb = whisper_mb(row, kind)
    if row is not None and (row.get("engine") == "parakeet" or model_id == PARAKEET_WORKER_ID):
        mb = _parakeet_mb(row, mb, audio_s)
    if resident:
        return Need("speech", model_id, mb, resident=True)
    if row is not None and row.get("present") is False:
        return None                                # not installed: making room for it would be pointless
    if mb is None:
        return None
    return Need("speech", model_id, mb)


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
    tts = tts_child(h, seen)
    free = None
    if kind == "vram":
        free = _num(h.get("vram_free_mb"))
    elif kind == "unified" and total_mb and rows is not None:
        free = max(0, int(total_mb * UNIFIED_BUDGET) - active_mb - sum(i.mb or 0 for i in lm))
    return MemorySnapshot(kind, total_mb, free, now, whisper, lm, worker_busy=bool(h.get("busy")), lm_rows=rows,
                          tts=tts)


def tts_child(health: dict, seen) -> TtsChild | None:
    """The worker's voice model from `/health`'s `tts` block (and the `idle` block's `tts` kind, when there): None
    unless it is loaded. Speaking = the block's `speaking` hint or the idle kind's `busy` (the voice slot is held)."""
    block = health.get("tts")
    if not isinstance(block, dict) or block.get("loaded") is not True:
        return None
    kind = ((idle_block(health) or {}).get("kinds") or {}).get("tts")
    kind = kind if isinstance(kind, dict) else {}
    models = [m for m in kind.get("models") or [] if isinstance(m, str) and m]
    ident = models[0] if models else "tts"
    mb = _num(kind.get("vram_mb"))
    if mb is None:
        mb = _num(block.get("vram_mb"))
    speaking = block.get("speaking") is True or kind.get("busy") is True
    return TtsChild(ident, mb, speaking=speaking, loaded_at=seen("tts", ident))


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


RESOLVE_TTL_SEC = 300.0                     # a worker's name -> addresses, cached (a LAN name rarely moves)
RESOLVE_TIMEOUT_SEC = 2.0                   # one lookup, in a thread; a slow or failed one = "not this host"


def host_identity(info) -> set[str]:
    """This host's own names and addresses as the host helper reports them (`host.json` `hostname`, `addresses`),
    lower-cased; empty when there is no helper (or an older one that does not report them)."""
    out: set[str] = set()
    if not isinstance(info, dict):
        return out
    name = info.get("hostname")
    if isinstance(name, str) and name.strip():
        name = name.strip().lower().rstrip(".")
        short = name.split(".")[0]
        out |= {name, short, f"{short}.local"}
    for a in info.get("addresses") or []:
        if isinstance(a, str) and a.strip() and not a.startswith("127."):
            out.add(a.strip().lower())
    return out


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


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
            label = (f"Whisper {a.get('name') or a['model']}" if a["target"] == "whisper"
                     else "the voice model" if a["target"] == "tts" else a["model"])
            bits = [f"freed {label}"]
            if a.get("gb_freed") is not None:
                bits.append(f"{a['gb_freed']:.1f} GB")
            if a.get("unload_sec") is not None:
                bits.append(f"{a['unload_sec']:.1f} s")
            parts.append(" · ".join(bits))
        return "; ".join(parts)
    return {"kept:answering": "kept: LM Studio was answering",
            "kept:not-allowed": "kept: not on the may-unload list",
            "kept:protected": "kept: protected in the settings",
            "kept:worker-busy": "kept: Whisper was transcribing",
            "kept:speaking": "kept: the voice model was speaking",
            # a text model that does not fit still runs (LM Studio offloads to the CPU); a speech model does not —
            # the worker's own 507 is the honest answer (BUG-7)
            "didnt-fit": "didn't fit — ran partly on CPU" if event.get("kind") != "speech"
                         else "didn't fit — the speech model could not load"}.get(outcome)


def _getaddrinfo(host: str) -> set[str]:
    return {ai[4][0].lower() for ai in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}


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
    change_fn = None          # #69: (topic) -> the console's change feed; set by Services

    def __init__(self, *, read_setting, write_setting, workers, pool, http_transport=None,
                 clock=time.monotonic, sleep=asyncio.sleep, events_max: int = EVENTS_MAX, whisper_in_use=None,
                 host_info=None, resolve=None):
        """`read_setting(key, default)` / `write_setting(key, value)` = the settings table; `workers` = the
        WorkerStore (rows), `pool` = the WorkerPool (`client(row).health()` is the fresh read). `http_transport`
        is LM Studio's transport (tests inject a fake). `attach(text_models)` wires the #54 residency in.

        `whisper_in_use(worker_id) -> bool` (review W2): True while a transcription job runs on that worker (for
        **all** its chunks, also between them, when `/health` says idle) or a live session is open there. Whisper
        is then never evicted — by Smart or Always — as if the worker were busy.

        `host_info() -> dict` = the host helper's `host.json` (`hostname`, `addresses`): a worker registered by the
        host's own LAN name/IP is then "this machine" too (BUG-2). `resolve(host) -> set[str]` resolves a worker's
        name (tests inject it; default `socket.getaddrinfo`, cached 5 min)."""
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
        self.host_info = host_info
        self._resolve_fn = resolve or _getaddrinfo
        self._resolved: dict[str, tuple[float, set[str]]] = {}
        self._resolving: dict[str, asyncio.Task] = {}
        # BUG-2 review W1: per domain key, whether freeing Whisper after a refused load let LM Studio load.
        # True -> the domain is treated as shared from now on; False -> never freed for a refused load again
        # (LM Studio is really elsewhere). In memory: a restart or a settings change forgets it.
        self._freed_helped: dict[str, bool] = {}
        # BUG-7: domains whose LM Studio list failed, so a transcription's "nothing to free" is logged once, not
        # on every job (a server that is off is not a decision, and it is never guessed at).
        self._lm_failed: set[str] = set()
        # The wildcard `"*"` in `gpu_share_may_unload`: named once per domain in the log, never per decision.
        self._wildcard_said: set[str] = set()
        # BUG-11: models the LM Studio proxy is making LM Studio load for Home Assistant: model key → (instance ids
        # that were already resident before it, when it noted the load). Any other instance of that model is ours.
        self._proxy_loads: dict[str, tuple[set[str], float]] = {}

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
        """The saved list, exactly as stored (the API and the card show it): exact model keys and/or the wildcard
        `"*"`. The decision expands the wildcard against the snapshot it runs on (`expand_allow`), never here."""
        raw = self._read("gpu_share_may_unload", [])
        return [k for k in raw if isinstance(k, str) and k.strip()][:MAY_UNLOAD_MAX] if isinstance(raw, list) else []

    # --- Q5: the idle rule + the owner's protected list
    def rule(self) -> str:
        """`idle` (any idle model may go, except the protected ones) or `allow_list` (the old rule).

        Migration, derived on every read and never written: a saved `gpu_share_rule` wins; with none saved, a
        `may_unload` the owner wrote by hand (exact keys, no `"*"`) stays `allow_list` — everything not on it was
        effectively protected, and that is kept — while `["*"]` and an empty list (the default, and the state the
        live app drifted into: BUG-11) become `idle` with nothing protected."""
        raw = self._read("gpu_share_rule", None)
        if raw in RULES:
            return raw
        legacy = self.may_unload()
        return "allow_list" if legacy and WILDCARD not in legacy else DEFAULT_RULE

    def protected(self) -> list[str]:
        raw = self._read("gpu_share_protected", [])
        return [k for k in raw if isinstance(k, str) and k.strip()][:PROTECTED_MAX] if isinstance(raw, list) else []

    def _allowance(self, override: list[str] | None = None) -> tuple[list[str], set[str], bool]:
        """`(allow keys, protected keys, idle_rule)` for one decision. An `override` (a Wyoming listener's `allow`,
        the proxy's) is the old explicit list — `["*"]` meaning "any idle model" — and the owner's protected list
        still applies on top of it."""
        protected = set(self.protected())
        if override is None:
            if self.rule() == "idle":
                return [], protected, True
            return self.may_unload(), protected, False
        keys = [k for k in override if isinstance(k, str) and k]
        if WILDCARD in keys:
            return [], protected, True
        return keys, protected, False

    # --- BUG-11: models the proxy loaded are ours (freeable whatever the rule)
    def note_proxy_load(self, model: str, loaded_before: set[str]) -> None:
        self._proxy_loads[model] = (set(loaded_before), self.clock())

    def note_proxy_release(self, model: str) -> None:
        self._proxy_loads.pop(model, None)

    def _ours_for(self, rows: list[dict] | None) -> set[str]:
        """Instance ids we loaded: the clean-up scope's (`text_models`) plus, for each model the proxy noted, every
        instance that was not resident before the proxy's request (older than an hour = not trusted any more)."""
        ours = set(self._ours())
        now = self.clock()
        for model, (before, at) in list(self._proxy_loads.items()):
            if now - at > PROXY_LOAD_TTL_SEC:
                self._proxy_loads.pop(model, None)
                continue
            row = next((r for r in rows or [] if r.get("key") == model), None)
            for inst in loaded_instances(row) if row else ():
                if inst["id"] not in before:
                    ours.add(inst["id"])
        return ours

    def _note_wildcard(self, domain_key: str) -> None:
        """Say once per domain that the wildcard is in effect — never list every model it expanded to."""
        if domain_key in self._wildcard_said:
            return
        self._wildcard_said.add(domain_key)
        log.info("gpu share: may_unload is \"*\" — any model LM Studio has loaded may be unloaded "
                 "(answering, claimed or recently loaded ones are kept)")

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
        return {"policy": self.policy(), "may_unload": self.may_unload(), "rule": self.rule(),
                "protected": self.protected(), "worker": self.worker_setting(),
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
            if any(WILDCARD in k and k.strip() != WILDCARD for k in keys):
                raise GpuShareError(422, f'may_unload takes "{WILDCARD}" (any model) or exact model keys — '
                                         "no other patterns")
            writes.append(("gpu_share_may_unload", list(dict.fromkeys(k.strip() for k in keys))))
            if fields.get("rule") is None:
                # an older client writing the list: its meaning picks the rule (`["*"]`/empty = idle, keys = list)
                clean = [k.strip() for k in keys]
                writes.append(("gpu_share_rule", "allow_list" if clean and WILDCARD not in clean else "idle"))
        if fields.get("rule") is not None:
            if fields["rule"] not in RULES:
                raise GpuShareError(422, f"rule must be one of {', '.join(RULES)}")
            writes.append(("gpu_share_rule", fields["rule"]))
        if fields.get("protected") is not None:
            keys = fields["protected"]
            if not isinstance(keys, list) or len(keys) > PROTECTED_MAX or not all(
                    isinstance(k, str) and 0 < len(k.strip()) <= MODEL_KEY_MAX and WILDCARD not in k for k in keys):
                raise GpuShareError(422, f"protected must be a list of at most {PROTECTED_MAX} exact model keys")
            writes.append(("gpu_share_protected", list(dict.fromkeys(k.strip() for k in keys))))
        if fields.get("worker") is not None:
            w = fields["worker"]
            if not isinstance(w, str) or not w.strip():
                raise GpuShareError(422, "worker must be auto, none or a worker id")
            w = w.strip()
            if w not in WORKER_KEYS and self.workers.row(w) is None:
                raise GpuShareError(422, f"unknown worker: {w}")
            if w not in WORKER_KEYS and not getattr(self.pool, "available", lambda r: True)(self.workers.row(w)):
                raise GpuShareError(422, f"worker {w} does not apply to this machine")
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
        if writes:
            self._freed_helped.clear()           # review W1: a settings change re-opens the question

    # ------------------------------------------------------------ the worker choices (BUG-12)
    def _detected_same_machine(self, row, lm_base_url: str | None) -> bool:
        """"Same machine" from the real detection (the URLs and the host's own addresses), never a fixed label."""
        if not lm_base_url or is_cloud(row):      # P6: a provider is never this machine (and is never looked up)
            return False
        return same_machine(row["url"], lm_base_url, self._local) or (
            self._on_this_host(row["url"]) and self._on_this_host(lm_base_url))

    async def worker_options(self) -> list[dict]:
        """What "Share memory with" may offer: enabled workers that answer and apply to this host (never an offline
        one, never the Mac-only builtin on Linux), each with whether it is detected on LM Studio's machine."""
        base_url = self._lm_base_url()
        await self.prime(None, base_url)
        try:
            rows = await self.pool.list_public()
        except Exception:                                    # noqa: BLE001 - the card still opens without choices
            log.warning("gpu share: could not list the workers", exc_info=True)
            return []
        out = []
        for w in rows:
            if not w.get("enabled") or w.get("available") is False or w.get("status") not in ("ready", "busy"):
                continue
            row = self.workers.row(w["id"])
            if row is not None and not is_cloud(row):        # P6: a cloud worker has no GPU to share
                out.append({"id": w["id"], "name": w["name"], "default": bool(w.get("is_default")),
                            "same_machine": self._detected_same_machine(row, base_url)})
        return out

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
        row = self._domain_worker(worker_id, setting)
        if row is None:
            return Domain(f"-|{root}", None, None, lm_base_url, False, "no worker is set up")
        explicit = setting not in WORKER_KEYS and setting == row["id"]
        key = f"{row['id']}|{root}"
        if explicit:
            shared, why = True, "chosen on the card"
        elif same_machine(row["url"], lm_base_url, self._local):
            shared, why = True, "same machine"
        elif self._on_this_host(row["url"]) and self._on_this_host(lm_base_url):
            shared, why = True, "same machine (this host's own address)"
        elif self._freed_helped.get(key):
            shared, why = True, "same memory — freeing Whisper let LM Studio load"
        else:
            shared, why = False, "LM Studio is on another machine — nothing to share"
        return Domain(key, row["id"], row["name"], lm_base_url, shared, why)

    def _domain_worker(self, worker_id: str | None, setting: str) -> dict | None:
        row = None
        if worker_id:
            row = self.workers.row(worker_id)
        elif setting != "auto":
            row = self.workers.row(setting)
        if row is None or is_cloud(row):            # P6: a provider has no memory to share (and is never resolved)
            return self.workers.default()
        return row

    async def prime(self, worker_id: str | None, lm_base_url: str | None) -> None:
        """Review W2 (round 3): resolve the names `domain_for` would need, off the event loop, before a decision —
        so an async caller sees the answer on its first call. Bounded (`RESOLVE_TIMEOUT_SEC`), never raises."""
        setting = self.worker_setting()
        if setting == "none" or not lm_base_url:
            return
        row = self._domain_worker(worker_id, setting)
        hosts = [h for h in (_host(row["url"]) if row else None, _host(lm_base_url)) if h]
        for host in hosts:
            if self._needs_resolving(host):
                await self._aresolve(host)

    def _needs_resolving(self, host: str) -> bool:
        if host in self._local or _is_ip(host):
            return False
        mine = self._this_host()
        if not mine or host in mine:
            return False
        hit = self._resolved.get(host)
        return hit is None or time.monotonic() - hit[0] >= RESOLVE_TTL_SEC

    async def _aresolve(self, host: str) -> set[str]:
        """One lookup per host at a time, in a thread, at most `RESOLVE_TIMEOUT_SEC`; a failure or a timeout is
        cached as "no addresses" for `RESOLVE_TTL_SEC` (5 min) like an answer — never retried in a loop."""
        task = self._resolving.get(host)
        if task is None:
            task = self._resolving[host] = asyncio.ensure_future(self._lookup(host))
            task.add_done_callback(lambda _t, h=host: self._resolving.pop(h, None))
        try:
            return await asyncio.shield(task)
        except Exception:
            return set()

    async def _lookup(self, host: str) -> set[str]:
        try:
            raw = await asyncio.wait_for(asyncio.to_thread(self._resolve_fn, host), RESOLVE_TIMEOUT_SEC)
            addrs = {a.lower() for a in raw or () if isinstance(a, str)}
        except (OSError, UnicodeError, ValueError, asyncio.TimeoutError) as e:
            log.info("gpu share: could not resolve the worker's host name (%s)", type(e).__name__)
            addrs = set()
        self._resolved[host] = (time.monotonic(), addrs)
        return addrs

    def _this_host(self) -> set[str]:
        if self.host_info is None:
            return set()
        try:
            return host_identity(self.host_info())
        except Exception:
            log.warning("gpu share: could not read the host helper's addresses", exc_info=True)
            return set()

    def _cached_addresses(self, host: str) -> set[str]:
        """The resolve cache only — never a lookup on the event loop (review W2). A miss (or a stale entry)
        starts a bounded background lookup when a loop is running and answers "no addresses" for now."""
        hit = self._resolved.get(host)
        if hit is not None and time.monotonic() - hit[0] < RESOLVE_TTL_SEC:
            return hit[1]
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return set() if hit is None else hit[1]
        if host not in self._resolving:
            asyncio.ensure_future(self._aresolve(host))
        return set() if hit is None else hit[1]

    def _on_this_host(self, url: str | None) -> bool:
        """BUG-2: the URL points at the machine the app runs on — "this machine" as the container sees it, or the
        host's own LAN name/address as the host helper reports it (directly or once resolved)."""
        host = _host(url)
        if not host:
            return False
        if host in self._local:
            return True
        mine = self._this_host()
        if not mine:
            return False
        if host in mine:
            return True
        return not _is_ip(host) and bool(self._cached_addresses(host) & mine)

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
            # fresh (2026-10-30): this read feeds a **decision** ("does it fit", "what would freeing give back"),
            # and the worker's cached `vram_free_mb` is up to 3 s old — the stale figure is what made the proxy
            # skip freeing the speech child and LM Studio then fail the load.
            try:
                h = await self.pool.client(row).health(fresh=True)
            except TypeError:                        # an older/foreign client without the keyword
                h = await self.pool.client(row).health()
        except Exception as e:                       # an offline worker is "nothing known", never a failure
            log.info("gpu share: the worker's /health did not answer (%s: %s)", type(e).__name__, e)
            return None
        return h if isinstance(h, dict) else None

    async def snapshot(self, domain: Domain, *, read_lm: bool = True, health=_ABSENT) -> MemorySnapshot:
        """A fresh picture: the worker's own `/health` (never the pool's cached probe) and LM Studio's list.

        `health` reuses a `/health` the caller already read (BUG-7 reads it once to know the need first); `_ABSENT`
        reads it here."""
        if health is _ABSENT:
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
            health, rows, now=now, ours=self._ours_for(rows),
            in_flight=lambda key: self.inflight.count(domain.lm_base_url, key),
            footprint=lambda key, ctx: self.footprint(domain.key, key),
            seen=lambda kind, ident: self._seen_at(domain.key, kind, ident, now, live))
        try:
            in_use = bool(domain.worker_id and self.whisper_in_use(domain.worker_id))
        except Exception:
            log.warning("gpu share: could not tell whether the worker is transcribing", exc_info=True)
            in_use = True                            # unknown = assume a job could be running: never evict on a guess
        snap.worker_busy = snap.worker_busy or in_use
        read = {"whisper", "tts"} if health is not None else set()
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
        if (cfg or {}).get("source") == "lmstudio" and pol != "off":
            await self.prime(None, cfg.get("base_url"))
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
            keys, protected, idle_rule = self._allowance(allow)
            if idle_rule:
                self._note_wildcard(domain.key)
            decided = plan(snap, need, pol, allow=keys, protected=protected, idle_rule=idle_rule,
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

    # ------------------------------------------------------------ the decision for a speech task (BUG-7)
    async def prepare_speech(self, *, worker_id: str | None, model_id: str | None, task: str = "transcription",
                             audio_s: float | None = None, policy: str | None = None,
                             allow: list[str] | None = None,
                             short_by: tuple[int | None, int | None] | None = None) -> dict | None:
        """BUG-7: make room for a speech model **before** the worker loads it.

        `short_by=(need_mb, free_mb)` (BUG-11) is the worker's own 507: it already refused, so there is no swap
        credit (it made that room and still failed), the need and free figures are the worker's (the smaller free
        figure of the 507 and a fresh `/health` wins), and at least one idle eligible LM Studio instance is
        freed — never a protected or answering one. Used by the retry-once of a job chunk, a Wyoming command and
        Live's first window.

        A transcription whose speech model does not fit on the card has nothing left to free on the worker's side
        (it unloads its own Whisper and still answers 507) while an LM Studio model — the chat model Home Assistant
        loaded through the proxy, which HA never unloads — holds the memory. So the speech side makes the same
        decision the clean-up path makes, with the LM Studio part only: read the worker's `/health` once (its own
        `need_mb` for this model and `vram_free_mb`), and when the model does not fit, unload the idle LM Studio
        instances the plan allows — ours first, then the owner's `gpu_share_may_unload` models, by instance id,
        never one that is answering or claimed — wait for the memory to come back, and record one event (`task`,
        e.g. "transcription").

        Additive and quiet: nothing happens when the policy is off, `gpu_share_worker` is `none`, nothing is on
        the may-unload list (then no decision is made at all: never a guess about somebody else's model), the
        model is already resident or fits (also after the worker's own swap), the worker publishes no size for
        it, the domain shares no memory, or LM Studio does not answer its list (logged once, never guessed). The
        happy path costs one `/health` read and, on a CUDA card, no LM Studio call at all (a unified-memory
        budget needs LM Studio's list to be computed in the first place). Returns the event when one was
        recorded, else None; a failure here never fails the transcription.

        Bounded and never a reload: the decision waits at most `SPEECH_LOCK_TIMEOUT_SEC` for the domain lock (a
        clean-up holds it across its LM Studio load, `LOAD_TIMEOUT` 180 s — a job never waits for that), and the
        models it frees are not loaded back by us: LM Studio's own JIT loads a chat model again on Home
        Assistant's next request, while a model HA loaded explicitly stays unloaded until HA loads it again.
        """
        try:
            coro = self._prepare_speech(worker_id=worker_id, model_id=model_id, task=task, audio_s=audio_s,
                                        policy=policy, allow=allow, short_by=short_by)
            if short_by is None:
                return await coro
            # The cap bounds how long the caller waits, never the unloads themselves: the work keeps running as a
            # task (shielded from the timeout's cancellation) so an unload is never cut half-way and its event
            # is still recorded.
            task = asyncio.ensure_future(coro)
            _BACKGROUND.add(task)
            task.add_done_callback(_background_done)
            return await asyncio.wait_for(asyncio.shield(task), SHORT_RETRY_MAX_SEC)
        except TimeoutError:
            log.warning("gpu share: making room after a 507 took more than %.0f s — retrying as is", SHORT_RETRY_MAX_SEC)
            return None
        except Exception:                    # a GPU-sharing decision is an improvement, never a reason to fail a job
            log.warning("gpu share: could not make room for the speech model %s", model_id, exc_info=True)
            return None

    async def _prepare_speech(self, *, worker_id, model_id, task, audio_s, policy, allow,
                              short_by=None) -> dict | None:
        pol = self.policy(policy)
        if pol == "off" or self.worker_setting() == "none":
            return None
        base_url = self._lm_base_url()
        if not base_url:
            return None
        allowance = self._allowance(allow)       # an empty list still frees ours (BUG-11), never a foreign one
        await self.prime(worker_id, base_url)
        domain = self.domain_for(worker_id, base_url)
        if domain is None or not domain.shared or not domain.worker_id:
            return None
        lock = self._lock(domain.key)
        try:
            # Review W1: `prepare_text` holds this lock across LM Studio's load (LOAD_TIMEOUT, 180 s). A job or a
            # Live session must never wait on a clean-up: a held lock means "no decision", never a delay.
            await asyncio.wait_for(lock.acquire(), SPEECH_LOCK_TIMEOUT_SEC)
        except TimeoutError:
            log.info("gpu share: %s needs %s, but a clean-up holds the domain lock — making no room", task, model_id)
            return None
        try:
            return await self._decide_speech(domain, model_id=model_id, task=task, audio_s=audio_s,
                                             allowance=allowance, pol=pol, short_by=short_by)
        finally:
            lock.release()

    async def _decide_speech(self, domain: Domain, *, model_id, task, audio_s, allowance, pol,
                             need: Need | None = None, short_by=None) -> dict | None:
        """The decision itself, under the domain lock (review W1: bounded by the caller, never held across a load).

        `need` overrides the computed one, for a model the worker loads itself that its `models` list does not
        carry (the TTS child, 2026-10-30)."""
        t0 = self.clock()
        health = await self._health(domain)
        if need is None:
            need = speech_need(health, model_id, audio_s)
        if need is None and short_by is not None and model_id and _num(short_by[0]) is not None:
            need = Need("speech", model_id, int(short_by[0]))     # the worker's own 507 is the size
        if need is None:
            return None                      # the worker publishes no size for this id: nothing is decided
        margin = self.margin_mb()
        snap = await self.snapshot(domain, read_lm=False, health=health)
        short_need, short_free = (short_by or (None, None))
        if short_by is not None:
            # BUG-11: the worker said no. Its own figures decide (need as it computed it, free as it saw it, or a
            # fresh read when lower); it was already resident-free, so "resident" cannot be true here.
            need = replace(need, resident=False,
                           mb=need.mb if _num(short_need) is None else max(need.mb or 0, int(short_need)))
            if _num(short_free) is not None:
                snap.free_mb = int(short_free) if snap.free_mb is None else min(snap.free_mb, int(short_free))
        if need.resident:
            return None                      # already loaded: nothing to make room for
        # The worker releases its own resident Whisper when it loads another model (BUG-7's evidence: it unloaded
        # large-v3-turbo and only then answered 507 for large-v3), so that room counts first — its **weights**
        # only: the CUDA context stays in the process and is not returned to the card (review W2). For the TTS
        # child the worker now unloads Whisper too (2026-10-30), so all of its weights count.
        swap = sum(whisper_weights_mb(w.mb, snap.kind) for w in snap.whisper
                   if need.kind != "speech" or w.id != need.model)
        if short_by is not None:
            swap = 0                         # the worker already swapped its own models out and still came up short
        elif need.kind == "speech" and snap.tts is not None and not snap.tts.speaking:
            # MI (#64o): the worker stops its idle voice model itself before Whisper loads (`_acquire_whisper`),
            # so that room is counted too — an LM Studio model is not evicted for room the worker makes anyway
            # W7: its **declared** size reads ~230 MB above what the child really holds (3,300 vs 3,070 measured),
            # so a margin comes off — an LM Studio model is not skipped for room that is not there
            swap += max(0, (snap.tts.mb or 0) - TTS_SWAP_MARGIN_MB)
        if short_by is None and snap.free_mb is not None and snap.free_mb + swap - margin >= need.mb:
            return None                      # it fits: no LM Studio call at all
        free_override = snap.free_mb if short_by is not None else None
        snap = await self.snapshot(domain, read_lm=True, health=health)
        if free_override is not None:
            snap.free_mb = free_override
        if short_by is not None and snap.free_mb is None:
            return None
        if snap.lm_error is not None:
            if domain.key not in self._lm_failed:
                self._lm_failed.add(domain.key)
                log.warning("gpu share: LM Studio did not answer its model list (%s: %s) — %s frees nothing",
                            type(snap.lm_error).__name__, snap.lm_error, need.model)
            return None
        self._lm_failed.discard(domain.key)
        keys, protected, idle_rule = allowance
        if idle_rule:
            self._note_wildcard(domain.key)
        decided = plan(snap, need, pol, allow=keys, protected=protected, idle_rule=idle_rule,
                       claims=self.claims_for(domain.key), now=t0, margin_mb=margin,
                       min_resident_sec=self.min_resident_sec(), worker_frees_mb=swap)
        actions = await self._execute(domain, decided.actions)
        # a refused call waits for the worker's own figure, not for the margin (the margin picks what to free)
        free_after = await self._wait_for_room(domain, snap, need, actions, 0 if short_by is not None else margin,
                                               worker_frees_mb=swap)
        event = self._event(task, domain, pol, need, snap, decided, actions, free_after)
        event["sec"] = round(self.clock() - t0, 2)
        self._record(event)
        log.info("gpu share: %s needs %s on %s (%s MB free%s) → %s", task, need.model,
                 domain.worker_name or domain.worker_id, snap.free_mb,
                 f", {audio_s:.0f} s of audio" if audio_s else "", event["outcome"])
        return event

    async def free_whisper_after_failed_load(self, cfg: dict, *, task: str, reason: str) -> dict | None:
        """BUG-2: LM Studio refused to load the text model (no room for its KV cache) — release Whisper on the
        domain's worker so the caller can try the load **once** more. Answers the event when something was really
        freed (the idle voice model, Whisper, or both — `_really_freed`), else None (nothing to retry).

        The refused load is the evidence the decision before it lacked: a worker the URLs can't prove is on the
        same machine (a LAN address next to `host.docker.internal` — the laptop), or a Smart estimate below the
        real footprint. So this runs whether or not the domain looked shared, in every policy but **off**, and
        never with `gpu_share_worker: none` (no worker named). The usual guards still apply: Whisper is kept
        while it transcribes (worker busy / a job or live session on it) or while another task claims it."""
        if (cfg or {}).get("source") != "lmstudio" or self.policy() == "off":
            return None
        domain = self.domain_for(None, cfg.get("base_url"))
        if domain is None or not domain.worker_id:
            return None
        if self._freed_helped.get(domain.key) is False:
            log.info("gpu share: a freed Whisper did not help LM Studio load before — not freeing it again")
            return None
        model = cfg.get("model") or ""
        async with self._lock(domain.key):
            t0 = self.clock()
            snap = await self.snapshot(domain, read_lm=False)
            need = Need("text", model, None)
            decided = plan(snap, need, "always", claims=self.claims_for(domain.key), now=t0,
                           margin_mb=self.margin_mb(), min_resident_sec=0)
            if not decided.actions and decided.outcome == "fit":
                decided.outcome = "nothing-to-free"
            actions = await self._execute(domain, decided.actions)
            freed = _freed_names(actions)
            kept = {k["target"] for k in decided.kept} | {a["target"] for a in actions if not a["ok"]}
            # review S4 / QA (a), MI review W3: the words say what was really freed (the voice model, Whisper or
            # both) — never "freed" when nothing was, and no retry then
            decided.reason = f"LM Studio couldn't load {model} ({reason}) — " + (
                f"freed {' and '.join(freed)} to retry" if freed else
                "Whisper was busy or claimed, kept" if "whisper" in kept else
                "the voice model was speaking, kept" if "tts" in kept else "no Whisper model to free")
            free_after = await self._wait_for_room(domain, snap, need, actions, self.margin_mb())
            event = self._event(task, domain, self.policy(), need, snap, decided, actions, free_after)
            event["retry"] = True
            event["sec"] = round(self.clock() - t0, 2)
            self._record(event)
        return event if freed else None

    def retry_outcome(self, cfg: dict, loaded: bool) -> None:
        """Review W1: after a free + retry, say whether LM Studio then loaded. Loaded -> this domain shares one
        memory (treated as shared from now on, so the policy decides before the next load); still refused ->
        freeing Whisper there does not help, so it is never done again for a refused load (until a settings
        change or a restart)."""
        domain = self.domain_for(None, (cfg or {}).get("base_url"))
        if domain is None or not domain.worker_id:
            return
        if self._freed_helped.get(domain.key) is not loaded:
            log.info("gpu share: freeing Whisper %s LM Studio load on this domain", "let" if loaded else "did not let")
        self._freed_helped[domain.key] = bool(loaded)

    async def _execute(self, domain: Domain, actions: list[Unload]) -> list[dict]:
        """Run the unloads in order; each answers `{ok, freed_mb, unload_sec}` or why it stayed."""
        done = []
        for u in actions:
            t = self.clock()
            res = {"target": u.target, "model": u.model, "name": u.name, "who": u.who, "ok": False,
                   "freed_mb": None, "reload_ms": u.reload_ms}
            try:
                if u.target == "tts":
                    # MI (#64o): never waits — the worker answers 409 `speaking` rather than cut a sentence off
                    client = self.pool.client(self.workers.row(domain.worker_id))
                    body = await client.tts_unload(if_idle=True)
                    was = (body or {}).get("was_loaded") if isinstance(body, dict) else None
                    res.update(ok=True, freed_mb=0 if was is False else u.mb, was_loaded=was)
                    self._forget_seen(domain.key, "tts", u.model)
                elif u.target == "whisper":
                    client = self.pool.client(self.workers.row(domain.worker_id))
                    fn = getattr(client, "unload_model", None)
                    body = await (client.unload() if u.blanket or fn is None else fn(u.model))
                    freed = _num((body or {}).get("freed_mb")) if isinstance(body, dict) else None
                    was = (body or {}).get("was_loaded") if isinstance(body, dict) else None
                    if was is False:
                        freed = 0                    # it was not resident: nothing came back (MI review W3)
                    res.update(ok=True, freed_mb=freed if freed is not None else u.mb, was_loaded=was)
                    self._forget_seen(domain.key, "whisper", u.model)
                else:
                    await self._lm(domain.lm_base_url).unload_model(u.instance_id)
                    if u.who == "ours" and self.text_models is not None:
                        self.text_models.forget_instance(u.instance_id)
                    res.update(ok=True, freed_mb=u.mb)
                    self._forget_seen(domain.key, "lm", u.instance_id)
            except WorkerTtsError as e:
                if e.status != 409:
                    log.warning("gpu share: could not stop the voice model (%s)", e.code)
                    res["error"] = "WorkerTtsError"
                else:
                    res["kept"] = "speaking"
            except WorkerBusy:
                res["kept"] = "speaking" if u.target == "tts" else "worker-busy"
            except Exception as e:                   # best effort: the task still runs (CPU offload / 507)
                log.warning("gpu share: could not unload %s (%s: %s)", u.model, type(e).__name__, e)
                res["error"] = f"{type(e).__name__}"
            res["unload_sec"] = round(self.clock() - t, 2)
            done.append(res)
        return done

    async def _wait_for_room(self, domain: Domain, snap: MemorySnapshot, need: Need, done: list[dict],
                             margin_mb: int = 0, worker_frees_mb: int = 0) -> int | None:
        """CUDA frees VRAM asynchronously and `/health` caches nvidia-smi: re-read every 0.5 s (up to 5 s) until
        the need fits. Unified memory is computed from the sizes, so it needs no wait. `worker_frees_mb` is the
        room the worker makes itself when it loads (BUG-7), counted in the condition so a transcription does not
        wait for memory the worker will release."""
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
            if free + worker_frees_mb - margin_mb >= need.mb or self.clock() >= deadline:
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
        if actions and not any(a["ok"] for a in actions):
            for why in ("worker-busy", "speaking"):
                if any(a.get("kept") == why for a in actions):
                    outcome = KEPT_OUTCOME[why]
                    break
        return {"at": now_iso(), "task": task, "kind": need.kind,
                "domain": {"worker_id": domain.worker_id, "lm_host": netloc(domain.lm_base_url)},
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
        if event.get("actions") and self.change_fn is not None:     # #69: something was evicted or unloaded
            self.change_fn("gpu_share")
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
        await self.prime(None, base_url)
        domain = self.domain_for(None, base_url)
        memory = {"kind": None, "total_mb": None, "free_mb": None}
        if domain is not None and domain.worker_id:
            snap = await self.snapshot(domain)
            memory = {"kind": snap.kind, "total_mb": snap.total_mb, "free_mb": snap.free_mb}
        source = self.text_models.config()["source"] if self.text_models is not None else None
        return {**self.settings(), "source": source, "applies": source in ("lmstudio", "builtin"),
                "worker_options": await self.worker_options(),
                "domain": domain.public() if domain else None, "memory": memory,
                "footprints": self._footprints(), "events": self.events(EVENTS_MAX)}

    async def lm_models(self) -> list[dict]:
        """The dropdown and the "Loaded in LM Studio now" line: every model, each with its loaded instances."""
        base_url = self._lm_base_url()
        if not base_url:
            raise GpuShareError(409, "No LM Studio address is saved (System → Text model).", "no_lmstudio")
        try:
            rows = await self._lm(base_url).list_models()
        except LmStudioUnsupported as e:
            raise GpuShareError(409, str(e), "lmstudio_too_old") from e
        except LmStudioError as e:
            raise GpuShareError(502, str(e), "lmstudio_unreachable") from e
        domain = self.domain_for(None, base_url)
        ours, now, live = self._ours_for(rows), self.clock(), set()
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
            raise GpuShareError(409, "No LM Studio address is saved (System → Text model).", "no_lmstudio")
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
        event = {"at": now_iso(), "task": "manual", "kind": "text",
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
