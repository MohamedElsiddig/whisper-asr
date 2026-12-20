"""Wyoming listeners managed by the app (P10 MW2, docs/plans/WYOMING-PLAN.md §3.3–3.6, §5, §6).

ListenerStore   the `wyoming_listeners` table: rows, validation (ListenerInvalid -> 422 with `code` + `field`), CRUD.
WyomingManager  starts/stops one ListenerServer per enabled row. One asyncio.Lock serialises every change; one
                ConnBudget is shared by all listeners; each listener's ring and counters belong to the manager, so
                they survive an edit (restart) of that listener.

One table holds speech-to-text (`stt`) and text-to-speech (`tts`) rows. A row whose (type, engine) has no engine
factory is stored but never binds: state `error`, reason `engine_unavailable`. From MT, `tts` rows are served by
TtsListenerServer (wyoming_tts.py) with the Paradee (English) or Supertonic (Arabic) engine; the
accept path (allowlist, caps, lifetime) is BaseListenerServer's and the manager only picks the class. A tts row's
`model` is its engine's model id (set by the store) and its `voice` one of the engine's voices for the row's language
(the language's default when omitted; a language change without a voice moves to the new language's default). A TTS
listener whose model is not downloaded still listens: `describe` lists its voices and `synthesize` answers
`error{model_missing}`; `engine_state` says why.

Exposure (§5): the ports are published by deploy/compose.wyoming.yml on WYOMING_BIND. With a non-loopback bind a
listener with an empty allowlist refuses to start unless `allow_any` is set (`needs_allowlist`). With a loopback
bind the container's default gateway is trusted too: host clients (127.0.0.1:<port>) and `host.docker.internal`
callers arrive through Docker's publish as that gateway (measured on Docker Desktop 29.9.2, 2026-10-30), while a
container on the same bridge dialling the app's IP directly is still denied. Never with a LAN bind: on a Mac
(Docker Desktop) a LAN peer such as Home Assistant also arrives as the gateway, so a per-IP allowlist cannot admit
it on its own address; only `allow_any` would (the `mac_peer_hidden` caveat). On Linux the real peer is seen.

Never logs transcript text; this module logs ids, ports, states and exception types only.
"""
import asyncio
import ipaddress
import json
import logging
import re
import socket
import sqlite3
import struct
import time
from dataclasses import dataclass, field
from typing import Callable

from .db import Database
from .ids import now_iso, ulid
from .models import COHERE, DISPLAY, FALLBACK_MODELS, PARAKEET, TURBO_AR, WORKER_IDS, ModelInvalid, check_model
from .tts import SAMPLE, audio_sec, language_default, split_parts, voices_for, wav_bytes
from .tts_paradee import MODEL_ID as PARADEE_MODEL, VOICES as PARADEE_VOICES
from .tts_supertonic import MODEL_ID as SUPERTONIC_MODEL, VOICES as SUPERTONIC_VOICES
from .utterance import MAX_UTTERANCE_SEC
from .worker_client import tts_first_byte_timeout
from .wyoming import FrameError, info_languages, read_event, write_event
from .wyoming_server import (IDLE_SEC, MAX_CONN_PER_LISTENER, MAX_CONN_SEC, MAX_CONN_TOTAL, ConnBudget,
                             ListenerConfig, ListenerServer, OnResult, RecentRing)
from .wyoming_tts import TtsListenerServer

log = logging.getLogger("whisper_app.wyoming")

TYPES = ("stt", "tts")
ENGINES = {"stt": ("whisper", "parakeet"), "tts": ("paradee", "supertonic")}
# #68: a speech-to-text listener always has a fixed language (no `auto`): Home Assistant's own hint is only logged.
LANGUAGES = {"stt": ("en", "ar"), "tts": ("en", "ar")}
# engines narrower than their type; the first is a new listener's language. Supertonic S3: Arabic is Supertonic's;
# S5: LFM3 is retired from the app, English is Paradee's.
ENGINE_LANGUAGES = {"paradee": ("en",), "supertonic": ("ar",), "parakeet": ("en",)}
ENGINE_VOICES = {"paradee": PARADEE_VOICES, "supertonic": SUPERTONIC_VOICES}
# Text-to-speech engines: the model id a row gets and the voices it may pick (the first default one if omitted).
TTS_CATALOG = {"paradee": {"model": PARADEE_MODEL, "voices": tuple(v.name for v in PARADEE_VOICES),
                           "default": next(v.name for v in PARADEE_VOICES if v.default)},
               "supertonic": {"model": SUPERTONIC_MODEL, "voices": tuple(v.name for v in SUPERTONIC_VOICES),
                              "default": next(v.name for v in SUPERTONIC_VOICES if v.default)}}
DEFAULT_PORTS = (10310, 10319)
MAX_PORT_SPAN = 128                # 30 Oct: 100 -> 128 so HA's usual 10200-10302 fits (103 ports)
MAX_NAME = 40
MAX_ALLOW = 32
VOICE_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
# 9000 app · 9001 native worker · 10400 openWakeWord · 1234 LM Studio. 10200/10201 (Piper / HA's usual Wyoming
# ports) are free to use since 30 Oct (owner: reuse HA's existing Wyoming entries); a port that is really busy is still
# refused by the helper's preflight (port_in_use) and by the listener's own bind. APP_HOST_PORT and the LM Studio proxy's port (LM_PROXY_PORT, default 10320, P10 MP) are added from config.
RESERVED_PORTS = (9000, 9001, 10400, 1234)
PROXY_PORT_DEFAULT = 10320
FIELDS = ("type", "name", "enabled", "port", "language", "engine", "model", "worker_id", "fallback_model", "voice",
          "allow", "allow_any", "keep_in_history", "vocabulary")
RECENT_KEYS = ("at", "peer", "audio_sec", "language", "engine", "model", "worker", "fallback_from", "latency_ms",
               "outcome", "chars", "heard", "gpu",
               # P11 S3: `model` answered; what was asked, why the fallback answered, the language check's score
               "model_requested", "fallback_reason", "language_probability",
               # #68: what Home Assistant asked for, and whether it differs from the listener's fixed language
               "language_hint", "language_mismatch",
               # #70: how loud the audio arrived and what the far-field step did (numbers only)
               "level")
# a text-to-speech request: never the text (requested_voice / error only when they apply)
TTS_RECENT_KEYS = ("at", "peer", "chars", "voice", "voice_source", "requested_voice", "parts", "audio_sec", "gen_ms",
                   "first_audio_ms", "engine", "outcome", "error")
ENGINE_STATE_TIMEOUT_SEC = 5
TEST_TIMEOUT_SEC = 10
TTS_TEST_MARGIN_SEC = 15           # a Test = the first-byte wait (a cold engine load, TTS_FIRST_BYTE_SEC) + this


def tts_test_timeout() -> float:
    """How long a TTS listener's Test may take: TTS_FIRST_BYTE_SEC (default 75 s) + 15 s = 90 s by default."""
    return tts_first_byte_timeout() + TTS_TEST_MARGIN_SEC

# The card's one-click presets (owner decisions #56/#60, tech lead 30 Oct). A tts preset is `available` once its
# engine has a factory (MT).
PRESETS = (
    # Owner layout (10 Nov): Speak on 10200/10201, Assist on 10300/10302. Only a NEW listener starts from these;
    # saved listeners are never migrated. Outside WYOMING_PORTS a preset takes the lowest free port in the range.
    {"key": "speak_en", "type": "tts", "name": "Speak EN", "port": 10200, "language": "en", "engine": "paradee",
     "model": PARADEE_MODEL, "voice": "af_heart"},
    {"key": "speak_ar", "type": "tts", "name": "Speak AR", "port": 10201, "language": "ar",
     "engine": "supertonic", "model": SUPERTONIC_MODEL, "voice": "ar_female"},
    # Owner, 13 Dec: English starts on Cohere ("superior" for commands); a default worker without it gets Large-v3.
    {"key": "assist_en", "type": "stt", "name": "Assist EN", "port": 10300, "language": "en", "engine": "whisper",
     "model": "cohere", "voice": None},
    # #68: Arabic starts on the dialect Turbo (CUDA worker only; a Mac or cloud default worker gets Large-v3).
    {"key": "assist_ar", "type": "stt", "name": "Assist AR", "port": 10302, "language": "ar", "engine": "whisper",
     "model": TURBO_AR, "voice": None},
)
PRESET_PENDING = "console_update_pending"
AR_SWITCH_KEY = "wyoming_ar_switch"


def _preset_gate(key: str) -> str | None:
    return None                      # every preset is available (the S5 LFM3 preset is gone)


PRESET_NO_PORT = "no_free_port"


def preset_ports(net: "NetConfig", used: set[int]) -> dict[str, int | None]:
    """BUG-9: each preset's port inside the configured range. A preset keeps its own default when that port is in
    the range, not reserved and not used by a listener; otherwise it gets the lowest free port in the range (not
    reserved, not used, not already given to an earlier preset). None when no port is left. Deterministic."""
    taken = set(used) | set(net.reserved_ports)
    out: dict[str, int | None] = {}
    defaults = [p["port"] for p in PRESETS
                if net.port_from <= p["port"] <= net.port_to and p["port"] not in taken]
    claimed = set(defaults)                       # a default that fits stays put, so later presets skip it
    for p in PRESETS:
        port = p["port"] if p["port"] in defaults else None
        if port is None:
            port = next((q for q in range(net.port_from, net.port_to + 1) if q not in taken and q not in claimed),
                        None)
            if port is not None:
                claimed.add(port)
        out[p["key"]] = port
    return out


class ListenerInvalid(ValueError):
    """Bad listener input (422). `code` is stable for the UI; `field` names the input it is about."""

    def __init__(self, code: str, field: str | None, message: str):
        super().__init__(message)
        self.code, self.field, self.message = code, field, message


# ---------------------------------------------------------------- network config
def _strict_port_range(raw: str) -> tuple[int, int]:
    """"10310-10319" or one port -> (from, to); ValueError when it is not a valid range."""
    parts = [int(p.strip()) for p in raw.split("-")]
    if len(parts) == 1:
        parts *= 2
    lo, hi = parts
    if not (1024 <= lo <= hi <= 65535) or hi - lo + 1 > MAX_PORT_SPAN:
        raise ValueError
    return lo, hi


def port_range_is_bad(value) -> bool:
    """True when WYOMING_PORTS is set but not a valid range: compose would publish the raw value while the app
    falls back to the default, so the overview warns (`bad_port_range`). Unset/empty is the default, not bad."""
    raw = str(value or "").strip()
    if not raw:
        return False
    try:
        _strict_port_range(raw)
        return False
    except ValueError:
        return True


def parse_port_range(value) -> tuple[int, int]:
    """WYOMING_PORTS ("10310-10319" or one port) -> (from, to). A bad value (not numbers, from > to, below 1024,
    above 65535, more than MAX_PORT_SPAN ports) -> the default with a warning; never raises."""
    raw = str(value or "").strip()
    try:
        return _strict_port_range(raw)
    except ValueError:
        log.warning("WYOMING_PORTS=%r is not a port range like 10310-10319 (1024-65535, at most %d ports); "
                    "using %d-%d", raw, MAX_PORT_SPAN, *DEFAULT_PORTS)
        return DEFAULT_PORTS


def is_loopback_host(host: str) -> bool:
    try:
        return ipaddress.ip_address((host or "").strip().strip("[]")).is_loopback
    except ValueError:
        return (host or "").strip().lower() == "localhost"


def default_gateway(path: str = "/proc/net/route") -> str | None:
    """The container's default gateway (Linux /proc/net/route), or None when unknown."""
    try:
        with open(path, encoding="ascii") as f:
            next(f, None)
            for line in f:
                cols = line.split()
                if len(cols) > 2 and cols[1] == "00000000" and int(cols[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(cols[2], 16)))
    except (OSError, ValueError, struct.error):
        return None
    return None


@dataclass
class NetConfig:
    bind: str = "127.0.0.1"                 # WYOMING_BIND: where the host publishes the range
    port_from: int = DEFAULT_PORTS[0]
    port_to: int = DEFAULT_PORTS[1]
    listen_host: str = "0.0.0.0"            # inside the container
    app_host_port: int = 9000
    published: bool = False                 # WYOMING_PUBLISHED=1, set by deploy/compose.wyoming.yml
    bad_ports: bool = False                 # WYOMING_PORTS was set but invalid (the default is used instead)
    proxy_port: int = PROXY_PORT_DEFAULT    # LM_PROXY_PORT (P10 MP): reserved for the LM Studio proxy

    @property
    def loopback_bind(self) -> bool:
        return is_loopback_host(self.bind)

    @property
    def reserved_ports(self) -> list[int]:
        return sorted({*RESERVED_PORTS, int(self.app_host_port), int(self.proxy_port)})

    @classmethod
    def from_settings(cls, s) -> "NetConfig":
        lo, hi = parse_port_range(s.wyoming_ports)
        published = str(s.wyoming_published or "").strip().lower() in ("1", "true", "yes", "on")
        return cls(bind=(s.wyoming_bind or "127.0.0.1").strip(), port_from=lo, port_to=hi,
                   listen_host=(s.wyoming_listen_host or "0.0.0.0").strip(), app_host_port=int(s.app_host_port),
                   published=published, bad_ports=port_range_is_bad(s.wyoming_ports),
                   proxy_port=int(getattr(s, "lm_proxy_port", PROXY_PORT_DEFAULT)))


@dataclass
class Limits:
    max_listeners: int = 8
    max_conn: int = MAX_CONN_PER_LISTENER
    max_conn_total: int = MAX_CONN_TOTAL
    idle_sec: float = IDLE_SEC
    max_conn_sec: float = MAX_CONN_SEC
    max_utterance_sec: int = MAX_UTTERANCE_SEC

    @classmethod
    def from_settings(cls, s) -> "Limits":
        return cls(max_listeners=int(s.wyoming_max_listeners), max_conn=int(s.wyoming_max_conn),
                   max_conn_total=int(s.wyoming_max_conn_total), idle_sec=float(s.wyoming_idle_sec),
                   max_conn_sec=float(s.wyoming_max_conn_sec))

    def public(self) -> dict:
        return {"max_listeners": self.max_listeners, "max_conn": self.max_conn,
                "max_conn_total": self.max_conn_total, "idle_sec": self.idle_sec,
                "max_conn_sec": self.max_conn_sec, "max_utterance_sec": self.max_utterance_sec}


# ---------------------------------------------------------------- store
def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _allow_entry(entry: str) -> str:
    """One allowlist entry -> its normal form: a single address as the plain IP, else the network (host bits
    cleared, as peer_allowed matches it)."""
    net = ipaddress.ip_network(entry.strip(), strict=False)
    return str(net.network_address) if net.prefixlen == net.max_prefixlen else str(net)


class ListenerStore:
    """Rows of `wyoming_listeners`, validated on every write. Rows come back as plain dicts with `allow` as a
    list and the flags as bools."""

    def __init__(self, db: Database, *, net: NetConfig, max_listeners: int = 8,
                 worker_exists: Callable[[str], bool] | None = None,
                 worker_is_cloud: Callable[[str], bool] | None = None):
        self.db, self.net, self.max_listeners = db, net, max_listeners
        self.worker_exists = worker_exists or (lambda _wid: False)
        self.worker_is_cloud = worker_is_cloud or (lambda _wid: False)     # P6: Home Assistant is always local
        self._ar_done: set = set(self._ar_state().get("workers") or {})     # workers whose #68 switch already ran
        self._migrate_stt_auto()
        self._migrate_lfm3_language()
        self._migrate_lfm3_arabic_to_supertonic()
        self._migrate_lfm3_english_to_paradee()

    def _migrate_stt_auto(self) -> int:
        """#68, one-time and idempotent: a speech-to-text listener no longer has `auto`. A stored one takes its model's
        language: Arabic for the dialect Turbo and for Large-v3 (the Arabic model), English for the rest. Logged once."""
        n = self.db.execute(
            "UPDATE wyoming_listeners SET language=CASE WHEN model IN (?, 'large-v3') THEN 'ar' ELSE 'en' END"
            " WHERE type='stt' AND language='auto'", (TURBO_AR,)).rowcount
        if n:
            log.info("wyoming: %d speech-to-text listener(s) stored as auto set to their model's language", n)
        return n

    def _ar_state(self) -> dict:
        value = self.db.get_setting(AR_SWITCH_KEY)
        return value if isinstance(value, dict) else {}

    def switch_arabic_to_turbo_ar(self, worker_id: str | None, default_worker_id: str | None,
                                  now: str | None = None) -> list[str]:
        """#68 (owner: switch Assist AR automatically, 68b4 A: now, even before the download), called when a probe lists
        the dialect Turbo on `worker_id` (present or not: until it is downloaded Large-v3 answers). Arabic Whisper
        listeners on Large-v3 that this worker serves (their pin, else `default_worker_id`) move to `turbo-ar`.

        One-time **per worker**: the first time a worker lists the model its switch runs and its id goes into
        `wyoming_ar_switch.workers` ({worker_id: [ids that moved]}), so it never runs again for that worker and a listener
        the owner puts back on Large-v3 stays there, also when other workers are probed later. A worker with no such
        listener when it first lists the model records an empty entry (a Large-v3 Arabic listener made later stays).
        A worker that never lists the model never switches. Returns the listener ids that moved (the caller restarts them)."""
        if worker_id in self._ar_done:                     # in memory: no database read on every probe
            return []
        with self.db.locked():
            state = self._ar_state()
            workers = dict(state.get("workers") or {})
            if worker_id in workers:
                self._ar_done.add(worker_id)
                return []
            rows = self.db.all("SELECT id, worker_id FROM wyoming_listeners WHERE type='stt' AND engine='whisper'"
                               " AND language='ar' AND model='large-v3'")
            mine = [r["id"] for r in rows if (r["worker_id"] or default_worker_id) == worker_id]
            at = now or now_iso()
            for lid in mine:
                self.db.execute("UPDATE wyoming_listeners SET model=?, updated_at=? WHERE id=?", (TURBO_AR, at, lid))
            workers[worker_id] = mine
            moved = [lid for ids in workers.values() for lid in ids]
            first = bool(mine) and not state.get("listener_ids")      # the first switch that really moved listeners
            self.db.set_setting(AR_SWITCH_KEY, {
                "at": at if first else state.get("at") or at,
                "listener_ids": moved,
                "worker_id": worker_id if first else state.get("worker_id") or worker_id,
                "seen": False if mine else bool(state.get("seen")),   # more listeners moved: show the note again
                "workers": workers})
            self._ar_done.add(worker_id)
        if mine:
            log.info("wyoming: %d Arabic listener(s) moved from Large-v3 to %s", len(mine), DISPLAY[TURBO_AR])
        return mine

    def ar_switch(self) -> dict | None:
        """What the one-time switch did, for the UI's one-time note: {at, listener_ids, worker_id, seen}, or None.
        `seen` is the server-side "Got it": once true the note is gone on every device (a later worker that moves more
        listeners shows it again)."""
        value = self._ar_state()
        if not value:
            return None
        return {"at": value.get("at"), "listener_ids": list(value.get("listener_ids") or []),
                "worker_id": value.get("worker_id"), "seen": bool(value.get("seen"))}

    def mark_ar_switch_seen(self) -> dict | None:
        """The owner dismissed the one-time note (68b3): remembered for every device. None when no switch ran."""
        with self.db.locked():
            value = self._ar_state()
            if not value:
                return None
            self.db.set_setting(AR_SWITCH_KEY, {**value, "seen": True})
        return self.ar_switch()

    def _migrate_lfm3_language(self) -> int:
        """QA-DR1-1, one-time and idempotent: before DR-1 an LFM3 row could be stored without a language, i.e. with
        the column default 'en' (MW2's `_defaults_for` wrote "en"), and it spoke Arabic because LFM3 had no English.
        After DR-1 such a row would speak English and refuse every edit, so put it back to 'ar'. A row with an
        `en_*` voice is a real DR-1 English listener and is left alone. Returns how many rows changed."""
        n = self.db.execute(
            "UPDATE wyoming_listeners SET language='ar' WHERE engine='lfm3' AND language='en'"
            " AND (voice IS NULL OR voice LIKE 'ar\\_%' ESCAPE '\\')").rowcount
        if n:
            log.info("wyoming: %d LFM3 listener(s) stored as English before DR-1 set back to Arabic", n)
        return n

    def _migrate_lfm3_arabic_to_supertonic(self) -> int:
        """Supertonic S3, one-time and idempotent: Arabic is Supertonic 3's now (LFM3 is English only). Every tts row
        with engine lfm3 and language ar (the stock "Speak AR" on 10201, off) becomes engine supertonic, model
        supertonic-3. Port, name, allow-list, voice (`ar_female`; the retired `ar_male` -> `ar_female`), `enabled` and
        the rest are kept: a listener the owner left off stays off; one that was on is left on and speaks with
        Supertonic once its model is downloaded. The worker pin goes (Supertonic runs in the app's companion).
        Returns how many rows changed; logged once."""
        n = self.db.execute(
            "UPDATE wyoming_listeners SET engine='supertonic', model=?, worker_id=NULL,"
            " voice=CASE WHEN voice='ar_male' THEN 'ar_female' ELSE voice END"
            " WHERE type='tts' AND engine='lfm3' AND language='ar'", (SUPERTONIC_MODEL,)).rowcount
        if n:
            log.info("wyoming: %d Arabic LFM3 listener(s) moved to Supertonic 3", n)
        return n

    def _migrate_lfm3_english_to_paradee(self) -> int:
        """Supertonic S5 (Q1 = B), one-time and idempotent: LFM3 is retired from the app, so every tts row still on
        engine lfm3 (English; Arabic ones were moved by the step above) becomes engine paradee, model paradee-8m-v1.2,
        voice the Paradee default. `enabled`, port, name and the allow-list are kept; the worker pin goes (Paradee
        runs in the app's companion). Returns how many rows changed; logged once."""
        n = self.db.execute(
            "UPDATE wyoming_listeners SET engine='paradee', model=?, worker_id=NULL, language='en', voice=?"
            " WHERE type='tts' AND engine='lfm3'", (PARADEE_MODEL, TTS_CATALOG["paradee"]["default"])).rowcount
        if n:
            log.info("wyoming: %d LFM3 listener(s) moved to Paradee (LFM3 is retired from the app)", n)
        return n

    # --- read ---
    @staticmethod
    def _view(r) -> dict | None:
        if r is None:
            return None
        row = dict(r)
        row.pop("name_key", None)
        try:
            row["allow"] = json.loads(row.get("allow") or "[]")
        except ValueError:
            row["allow"] = []
        for k in ("enabled", "allow_any", "keep_in_history", "vocabulary"):
            row[k] = bool(row[k])
        return row

    def rows(self) -> list[dict]:
        return [self._view(r) for r in self.db.all("SELECT * FROM wyoming_listeners ORDER BY port, id")]

    def row(self, lid: str) -> dict | None:
        return self._view(self.db.one("SELECT * FROM wyoming_listeners WHERE id=?", (lid,)))

    def count(self) -> int:
        return self.db.one("SELECT COUNT(*) AS n FROM wyoming_listeners")["n"]

    # --- write ---
    def create(self, body: dict) -> dict:
        with self.db.locked():
            row = self._check({"type": "stt", "enabled": True, "allow": [], "allow_any": False,
                               **_defaults_for(body.get("type", "stt"), body.get("engine"), body.get("voice")),
                               **_known(body)},
                              current=None)
            if self.count() >= self.max_listeners:
                raise ListenerInvalid("too_many_listeners", None,
                                      f"at most {self.max_listeners} listeners; remove one first")
            lid, at = ulid(), now_iso()
            self._write("INSERT INTO wyoming_listeners(id, type, name, name_key, enabled, port, language, engine,"
                        " model, worker_id, fallback_model, voice, allow, allow_any, keep_in_history, vocabulary,"
                        " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (lid, row["type"], row["name"], _name_key(row["name"]), int(row["enabled"]), row["port"],
                         row["language"], row["engine"], row["model"], row["worker_id"], row["fallback_model"],
                         row["voice"], json.dumps(row["allow"]), int(row["allow_any"]),
                         int(row["keep_in_history"]), int(row["vocabulary"]), at, at))
            return self.row(lid)

    def update(self, lid: str, changes: dict) -> dict | None:
        """Partial update (PATCH): only the given fields change; the merged row is validated as a whole.
        None when the listener does not exist."""
        with self.db.locked():
            current = self.row(lid)
            if current is None:
                return None
            changes = _known(changes)
            if "type" in changes and changes["type"] != current["type"]:
                raise ListenerInvalid("type_immutable", "type",
                                      "a listener's type cannot change; add a new listener instead")
            if current["type"] == "tts" and changes.get("engine", current["engine"]) != current["engine"]:
                # another engine: its own model, and its default voice unless one is sent
                changes = {"voice": None, **changes, "model": changes.get("model")}
            elif current["type"] == "tts" and "model" not in changes:
                changes["model"] = None             # the engine decides (a row from MW2 has none stored)
            elif current["type"] == "stt" and changes.get("engine", current["engine"]) != current["engine"]:
                # whisper <-> parakeet: the other engine's model, and the fallback only Parakeet has
                changes = {"model": None, "fallback_model": None, **changes}
            if current["type"] == "tts" and "voice" not in changes and \
                    changes.get("language", current["language"]) != current["language"]:
                # another language (DR-1: LFM3 speaks two): keep the voice only when it speaks the new one
                engine = changes.get("engine", current["engine"])
                names = {v.name for v in voices_for(ENGINE_VOICES.get(engine, ()), changes["language"])}
                if current["voice"] not in names:
                    changes["voice"] = None
            row = self._check({**current, **changes}, current=current)
            self._write("UPDATE wyoming_listeners SET name=?, name_key=?, enabled=?, port=?, language=?, engine=?,"
                        " model=?, worker_id=?, fallback_model=?, voice=?, allow=?, allow_any=?, keep_in_history=?,"
                        " vocabulary=?, updated_at=? WHERE id=?",
                        (row["name"], _name_key(row["name"]), int(row["enabled"]), row["port"], row["language"],
                         row["engine"], row["model"], row["worker_id"], row["fallback_model"], row["voice"],
                         json.dumps(row["allow"]), int(row["allow_any"]), int(row["keep_in_history"]),
                         int(row["vocabulary"]), now_iso(), lid))
            return self.row(lid)

    def set_enabled(self, lid: str, enabled: bool) -> dict | None:
        """Turning on re-validates the row (its port may have left a changed WYOMING_PORTS range); turning off
        never fails, so a stale row can always be stopped."""
        if enabled:
            return self.update(lid, {"enabled": True})
        with self.db.locked():
            if self.row(lid) is None:
                return None
            self.db.execute("UPDATE wyoming_listeners SET enabled=0, updated_at=? WHERE id=?", (now_iso(), lid))
            return self.row(lid)

    def delete(self, lid: str) -> bool:
        return self.db.execute("DELETE FROM wyoming_listeners WHERE id=?", (lid,)).rowcount > 0

    def _write(self, sql: str, params: tuple) -> None:
        try:
            self.db.execute(sql, params)
        except sqlite3.IntegrityError as e:          # a race the checks above did not see
            if "name_key" in str(e):
                raise ListenerInvalid("name_taken", "name", "another listener already has this name") from None
            raise ListenerInvalid("port_taken", "port", "another listener already uses this port") from None

    # --- validation (in the documented order; the first problem wins) ---
    def _check(self, r: dict, *, current: dict | None) -> dict:
        own = current["id"] if current else None
        typ = r.get("type")
        if typ not in TYPES:
            raise ListenerInvalid("bad_type", "type", "type must be stt or tts")
        name = r.get("name")
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 1 <= len(name) <= MAX_NAME:
            raise ListenerInvalid("bad_name", "name", f"name must be 1-{MAX_NAME} characters")
        if self.db.one("SELECT 1 FROM wyoming_listeners WHERE name_key=? AND id IS NOT ?", (_name_key(name), own)):
            raise ListenerInvalid("name_taken", "name", "another listener already has this name")
        port = r.get("port")
        if isinstance(port, bool) or not isinstance(port, int) or not self.net.port_from <= port <= self.net.port_to:
            raise ListenerInvalid("port_out_of_range", "port",
                                  f"port must be in {self.net.port_from}-{self.net.port_to} (WYOMING_PORTS)")
        if port in self.net.reserved_ports:
            raise ListenerInvalid("port_reserved", "port", f"port {port} is reserved for another service")
        if self.db.one("SELECT 1 FROM wyoming_listeners WHERE port=? AND id IS NOT ?", (port, own)):
            raise ListenerInvalid("port_taken", "port", "another listener already uses this port")
        engine = r.get("engine")
        if engine not in ENGINES[typ]:
            raise ListenerInvalid("bad_engine", "engine", f"engine must be one of {', '.join(ENGINES[typ])}")
        language = r.get("language")
        allowed = ENGINE_LANGUAGES.get(engine, LANGUAGES[typ])
        if language not in allowed:
            raise ListenerInvalid("bad_language", "language", f"language must be one of {', '.join(allowed)}")
        model = r.get("model")
        if typ == "stt":
            try:
                model = check_model(model, PARAKEET if engine == "parakeet" else "turbo", allow_ar=True,
                                    allow_cohere=True)
            except ModelInvalid as e:
                raise ListenerInvalid("bad_model", "model", str(e)) from None
            if model == TURBO_AR and language != "ar":      # #68: the dialect Turbo reads Arabic only
                raise ListenerInvalid("bad_language", "language", f"{DISPLAY[TURBO_AR]} only reads Arabic: "
                                                                  "language must be ar")
            if model == COHERE and language == "auto":      # the worker answers language_required for Cohere + auto
                raise ListenerInvalid("bad_language", "language", f"{DISPLAY[COHERE]} needs a language, not auto")
            if (model == PARAKEET) != (engine == "parakeet"):
                raise ListenerInvalid("bad_model", "model", "parakeet listeners use model parakeet-v2; "
                                                            "whisper listeners turbo or large-v3")
        else:
            want = TTS_CATALOG[engine]["model"]
            if model is not None and model != want:
                raise ListenerInvalid("bad_model", "model", f"{engine} speaks with {want}; pick a voice instead")
            model = want
        worker_id = r.get("worker_id") or None
        if worker_id is not None and (not isinstance(worker_id, str) or not self.worker_exists(worker_id)):
            raise ListenerInvalid("unknown_worker", "worker_id", "unknown worker")
        if worker_id is not None and self.worker_is_cloud(worker_id):
            raise ListenerInvalid("cloud_not_allowed", "worker_id",
                                  "a cloud worker can't serve Home Assistant: audio would leave this machine")
        fallback = r.get("fallback_model")
        if engine == "parakeet":                      # P11 S3: required, turbo by default, never "none"
            fallback = "turbo" if fallback in (None, "") else fallback
            if fallback not in FALLBACK_MODELS:
                raise ListenerInvalid("bad_fallback_model", "fallback_model",
                                      f"fallback_model must be one of {', '.join(FALLBACK_MODELS)}")
        elif fallback is not None:
            raise ListenerInvalid("not_applicable", "fallback_model", f"{engine} has no fallback model")
        voice = r.get("voice")
        if typ == "stt" and voice is not None:
            raise ListenerInvalid("not_applicable", "voice", "a speech-to-text listener has no voice")
        if typ == "tts" and voice is not None and (not isinstance(voice, str) or not VOICE_RE.match(voice)):
            raise ListenerInvalid("bad_voice", "voice", "voice must be 1-40 of a-z, 0-9, _ and -")
        if typ == "tts":
            cat = TTS_CATALOG[engine]
            spoken = [v.name for v in voices_for(ENGINE_VOICES[engine], language)]
            if voice is None:
                voice = language_default(ENGINE_VOICES[engine], language)
            elif voice not in cat["voices"]:
                raise ListenerInvalid("bad_voice", "voice", f"{engine} voices: {', '.join(cat['voices'])}")
            elif voice not in spoken:
                raise ListenerInvalid("bad_voice", "voice", f"{engine} {language} voices: {', '.join(spoken)}")
        flags = {}
        for k in ("enabled", "allow_any", "keep_in_history", "vocabulary"):
            if not isinstance(r.get(k), bool):
                raise ListenerInvalid("bad_value", k, f"{k} must be true or false")
            flags[k] = r[k]
        if typ == "tts":
            for k in ("keep_in_history", "vocabulary"):
                if flags[k]:
                    raise ListenerInvalid("not_for_tts", k, f"{k} is for speech-to-text listeners only")
        allow = _check_allow(r.get("allow"))
        return {"type": typ, "name": name, "port": port, "engine": engine, "language": language, "model": model,
                "worker_id": worker_id, "fallback_model": fallback, "voice": voice, "allow": allow, **flags}


def _known(body: dict) -> dict:
    return {k: v for k, v in (body or {}).items() if k in FIELDS}


def _defaults_for(typ, engine=None, voice=None) -> dict:
    """Create defaults: Dictionary on for speech-to-text, off (not applicable) for text-to-speech; a text-to-speech
    listener speaks its engine's first language (Paradee English, Supertonic Arabic) unless the body names one, or names a
    voice of that engine that speaks exactly one language (`supertonic` + `ar_female` without a language -> ar)."""
    language = ENGINE_LANGUAGES.get(engine, ("en",))[0] if typ == "tts" else "en"
    if typ == "tts" and isinstance(voice, str):
        v = next((x for x in ENGINE_VOICES.get(engine, ()) if x.name == voice), None)
        if v is not None and len(v.languages) == 1:
            language = v.languages[0]
    return {"language": language, "keep_in_history": False, "vocabulary": typ != "tts",
            **({"engine": "whisper"} if typ == "stt" else {})}


def _check_allow(value) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_ALLOW:
        raise ListenerInvalid("bad_allow", "allow", f"allow must be a list of at most {MAX_ALLOW} IPs or networks")
    out: list[str] = []
    for entry in value:
        if not isinstance(entry, str) or not entry.strip():
            raise ListenerInvalid("bad_allow", "allow", "each allow entry must be an IP or a network (CIDR)")
        try:
            norm = _allow_entry(entry)
        except ValueError:
            raise ListenerInvalid("bad_allow", "allow", f"not an IP or network: {entry.strip()[:64]}") from None
        if norm not in out:
            out.append(norm)
    return out


check_allow = _check_allow      # P10 MP: the LM Studio proxy validates its allowlist with the same rules


# ---------------------------------------------------------------- manager
EngineFactory = Callable[[ListenerConfig], object]


@dataclass
class _Slot:
    """What the manager keeps per listener id, across restarts of its server."""
    ring: RecentRing = field(default_factory=RecentRing)
    denied: int = 0
    last_denied: dict | None = None
    refused_cap: int = 0
    closed_lifetime: int = 0
    server: ListenerServer | None = None
    state: str = "off"
    reason: str | None = None
    test_wav: bytes | None = None            # tts: the last Test's audio (memory only)

    def fold(self, srv: ListenerServer, since: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
        """Keep a server's counters (what it counted after `since`, an earlier fold's return value). Returns the
        server's counters now, so a later fold adds only what changed in between."""
        now = (srv.denied, srv.refused_cap, srv.closed_lifetime)
        self.denied += now[0] - since[0]
        self.refused_cap += now[1] - since[1]
        self.closed_lifetime += now[2] - since[2]
        if srv.last_denied is not None:
            self.last_denied = srv.last_denied
        return now


class WyomingManager:
    def __init__(self, store: ListenerStore, *, engines: dict[tuple[str, str], EngineFactory], net: NetConfig,
                 limits: Limits, on_result: OnResult | None = None,
                 platform: Callable[[], str | None] | str | None = None,
                 gateway_fn: Callable[[], str | None] = default_gateway, server_cls=ListenerServer,
                 tts_server_cls=TtsListenerServer, turbo_ar_possible: Callable[[], bool] | None = None,
                 cohere_possible: Callable[[], bool] | None = None,
                 enhance_fn: Callable[[], dict] | None = None):
        self.store, self.engines, self.net, self.limits = store, engines, net, limits
        self.on_result = on_result
        self._platform = platform
        self.gateway_fn = gateway_fn
        self.server_cls = server_cls
        self.tts_server_cls = tts_server_cls
        self.enhance_fn = enhance_fn          # #70: -> {enhance, denoise}, read per utterance by the STT servers
        # #68: does the default worker list the dialect Turbo? (False for a cloud worker or one that does not offer it:
        # the `assist_ar` preset then falls back to large-v3.) Default: yes.
        self.turbo_ar_possible = turbo_ar_possible or (lambda: True)
        self.cohere_possible = cohere_possible or (lambda: True)
        self.budget = ConnBudget(limits.max_conn_total)
        self._slots: dict[str, _Slot] = {}
        self._lock = asyncio.Lock()
        self._stopped = False
        self.change_fn: Callable[[str], None] | None = None     # #69: (topic) -> the console's change feed

    # --- lifecycle ---
    async def start(self) -> None:
        """Start every enabled listener. Never raises: a listener that cannot start shows its state."""
        self._stopped = False
        try:
            rows = self.store.rows()
        except Exception as e:                              # noqa: BLE001 - the app must still start
            log.error("wyoming: could not read listeners (%s)", type(e).__name__)
            return
        for row in rows:
            try:
                await self.apply(row["id"])
            except Exception as e:                          # noqa: BLE001
                log.error("wyoming listener=%s could not start (%s)", row["id"], type(e).__name__)
        n = sum(1 for s in self._slots.values() if s.state == "listening")
        if rows:
            log.info("wyoming: %d of %d listener(s) listening (bind %s, ports %d-%d)", n, len(rows), self.net.bind,
                     self.net.port_from, self.net.port_to)

    async def stop(self) -> None:
        async with self._lock:
            self._stopped = True
            for slot in self._slots.values():
                await self._stop_slot(slot)

    async def apply(self, lid: str) -> None:
        """(Re)start one listener from its stored row: the old server stops, a new one starts if enabled. A row
        that is gone is forgotten. Other listeners are untouched."""
        async with self._lock:
            if self._stopped:
                return
            row = self.store.row(lid)
            if row is None:
                slot = self._slots.pop(lid, None)
                if slot is not None:
                    await self._stop_slot(slot)
                return
            slot = self._slots.setdefault(lid, _Slot())
            slot.ring.on_change = self._changed             # #69: Recent requests and counters, memory only
            await self._stop_slot(slot)
            await self._start_slot(slot, row)
            self._changed()                              # #69: listening, off or an error (a bind that failed)

    async def worker_models(self, worker_id: str, listed, default_worker_id: str | None) -> list[str]:
        """#68: a probe of `worker_id` listed its models. When the dialect Turbo is listed there (downloaded or not: 68b4 A),
        the one-time switch of the Arabic Large-v3 listeners runs and the ones that moved restart on the new model.
        A worker that never lists it (a Mac, a worker from before #68) never triggers it. Returns their ids."""
        if not any(isinstance(m, dict) and m.get("id") == WORKER_IDS[TURBO_AR] for m in listed or ()):
            return []
        moved = self.store.switch_arabic_to_turbo_ar(worker_id, default_worker_id)
        for lid in moved:
            await self.apply(lid)
        return moved

    async def remove(self, lid: str) -> None:
        async with self._lock:
            slot = self._slots.pop(lid, None)
            if slot is not None:
                await self._stop_slot(slot)
                self._changed()

    def _changed(self) -> None:
        if self.change_fn is not None:
            self.change_fn("wyoming")

    async def _stop_slot(self, slot: _Slot) -> None:
        srv = slot.server
        try:
            if srv is not None:
                # Fold before the await: public() reads the slot alone once `server` is None, so the counters must
                # already be in it (they would dip while srv.stop() runs). Anything counted during the stop is added
                # after, even when srv.stop() raises (the error still propagates to the caller).
                seen = slot.fold(srv)
                slot.server = None
                try:
                    await srv.stop()
                finally:
                    slot.fold(srv, since=seen)
        finally:
            slot.state, slot.reason = "off", None

    async def _start_slot(self, slot: _Slot, row: dict) -> None:
        if not row["enabled"]:
            return
        factory = self.engines.get((row["type"], row["engine"]))
        if factory is None:
            slot.state, slot.reason = "error", "engine_unavailable"
            return
        if not self.net.loopback_bind and not row["allow"] and not row["allow_any"]:
            slot.state, slot.reason = "error", "needs_allowlist"
            return
        cfg = ListenerConfig.from_row(row)
        kw = {"host": self.net.listen_host, "max_conn": self.limits.max_conn, "budget": self.budget,
              "idle_sec": self.limits.idle_sec, "recent": slot.ring, "max_conn_sec": self.limits.max_conn_sec,
              "extra_allowed": self._extra_allowed()}
        if row["type"] == "tts":
            srv = self.tts_server_cls(cfg, factory(cfg), **kw)
        else:
            if self.enhance_fn is not None:
                kw["enhance_fn"] = self.enhance_fn
            srv = self.server_cls(cfg, factory(cfg), on_result=self.on_result, **kw)
        await srv.start()
        if srv.state == "listening":
            slot.server, slot.state, slot.reason = srv, "listening", None
            return
        slot.state, slot.reason = "error", srv.reason or "bind_failed"
        await srv.stop()                                    # nothing bound; resets the server's own state only
        slot.fold(srv)

    def _extra_allowed(self) -> list[str]:
        """Docker's gateway, trusted only while the range is published on loopback (the host's own clients)."""
        if not self.net.loopback_bind:
            return []
        try:
            gw = self.gateway_fn()
        except Exception:                                   # noqa: BLE001 - unknown gateway = trust nothing extra
            gw = None
        return [gw] if gw else []

    # --- views ---
    @property
    def platform(self) -> str:
        p = self._platform() if callable(self._platform) else self._platform
        return p if p in ("darwin", "linux") else "unknown"

    def state(self, lid: str) -> tuple[str, str | None]:
        slot = self._slots.get(lid)
        return (slot.state, slot.reason) if slot is not None else ("off", None)

    def port_of(self, lid: str) -> int | None:
        slot = self._slots.get(lid)
        return slot.server.port if slot is not None and slot.server is not None else None

    def public(self, row: dict) -> dict:
        slot = self._slots.get(row["id"]) or _Slot()
        srv = slot.server
        languages = info_languages(row["language"]) if row["type"] == "stt" else [row["language"]]
        return {
            **row,
            "state": slot.state, "reason": slot.reason, "info_languages": languages,
            "connections": srv.connections if srv else 0,
            "denied": slot.denied + (srv.denied if srv else 0),
            "last_denied": (srv.last_denied if srv and srv.last_denied else None) or slot.last_denied,
            "refused_cap": slot.refused_cap + (srv.refused_cap if srv else 0),
            "closed_lifetime": slot.closed_lifetime + (srv.closed_lifetime if srv else 0),
            "recent": ([{k: e[k] for k in TTS_RECENT_KEYS if k in e} for e in slot.ring.list()]
                       if row["type"] == "tts" else [{k: e.get(k) for k in RECENT_KEYS} for e in slot.ring.list()]),
        }

    def engine_for(self, row: dict):
        """The engine a listener uses: its running server's, else a fresh one from the factory (None: no factory)."""
        slot = self._slots.get(row["id"])
        if slot is not None and slot.server is not None:
            return slot.server.engine
        factory = self.engines.get((row["type"], row["engine"]))
        return factory(ListenerConfig.from_row(row)) if factory is not None else None

    async def engine_state(self, row: dict) -> dict | None:
        """tts rows: {ready, reason} from the engine (model_missing | offline | not_supported | loading); stt Parakeet
        rows: {ready, reason, fallback_ready} (addon_missing | not_supported | model_missing | offline; the listener
        stays listening on its fallback); stt Whisper rows: None."""
        if row["type"] == "stt":
            if row["engine"] == "parakeet":
                return await self._parakeet_state(row)
            return await self._turbo_ar_state(row) if row["model"] == TURBO_AR else None
        if row["type"] != "tts":
            return None
        engine = self.engine_for(row)
        if engine is None:
            return {"ready": False, "reason": "not_supported"}
        try:
            ready, reason = await asyncio.wait_for(engine.state(), ENGINE_STATE_TIMEOUT_SEC)
        except TimeoutError:
            return {"ready": False, "reason": "offline"}
        except Exception as e:                              # noqa: BLE001 - a view never fails on one engine
            log.warning("wyoming listener=%s engine state failed (%s)", row["id"], type(e).__name__)
            return {"ready": False, "reason": "offline"}
        return {"ready": bool(ready), "reason": reason}

    async def _turbo_ar_state(self, row: dict) -> dict:
        """#68: a dialect Turbo listener: `{ready, reason, fallback_ready}`. `reason` is `not_downloaded` (Large-v3
        answers meanwhile, the listener stays listening), `addon_missing`, `not_supported` or `offline`; null when ready."""
        engine = self.engine_for(row)
        if engine is None or not hasattr(engine, "turbo_ar_state"):
            return {"ready": False, "reason": "not_supported", "fallback_ready": False}
        try:
            ready, reason, fb = await asyncio.wait_for(engine.turbo_ar_state(row["worker_id"]),
                                                       ENGINE_STATE_TIMEOUT_SEC)
        except Exception as e:                              # noqa: BLE001 - a view never fails on one engine
            log.warning("wyoming listener=%s engine state failed (%s)", row["id"], type(e).__name__)
            return {"ready": False, "reason": "offline", "fallback_ready": False}
        return {"ready": bool(ready), "reason": reason, "fallback_ready": bool(fb)}

    async def _parakeet_state(self, row: dict) -> dict:
        engine = self.engine_for(row)
        if engine is None or not hasattr(engine, "state"):
            return {"ready": False, "reason": "not_supported", "fallback_ready": False}
        try:
            ready, reason, fb = await asyncio.wait_for(
                engine.state(worker_id=row["worker_id"], fallback=row["fallback_model"]), ENGINE_STATE_TIMEOUT_SEC)
        except Exception as e:                              # noqa: BLE001 - a view never fails on one engine
            log.warning("wyoming listener=%s engine state failed (%s)", row["id"], type(e).__name__)
            return {"ready": False, "reason": "offline", "fallback_ready": False}
        return {"ready": bool(ready), "reason": reason, "fallback_ready": bool(fb)}

    async def with_engine_states(self, listeners: list[dict]) -> list[dict]:
        states = await asyncio.gather(*(self.engine_state(r) for r in listeners))
        return [{**r, "engine_state": st} for r, st in zip(listeners, states)]

    def test_wav(self, lid: str) -> bytes | None:
        slot = self._slots.get(lid)
        return slot.test_wav if slot is not None else None

    def warnings(self, rows: list[dict]) -> list[str]:
        out = []
        if self.platform == "darwin":
            out.append("mac_peer_hidden")
        elif self.platform == "unknown":
            out.append("peer_unknown")
        if self.net.bad_ports:
            out.append("bad_port_range")
        enabled = [r for r in rows if r["enabled"]]
        if enabled and not self.net.published:
            out.append("not_published")
        if not self.net.loopback_bind:
            for r in enabled:
                if r["allow_any"]:
                    out.append(f"lan_open:{r['id']}")
                elif not r["allow"]:
                    out.append(f"needs_allowlist:{r['id']}")
        return out

    def presets(self, rows: list[dict] | None = None) -> list[dict]:
        """`model` of `assist_ar` is `turbo-ar`, or `large-v3` when the default worker does not list it (#68).
        `reason` is null, `console_update_pending` for a preset the console cannot save yet (DR-1 gate), or
        `no_free_port` when the range has no port left for it. The port follows WYOMING_PORTS (BUG-9)."""
        used = {r["port"] for r in (self.store.rows() if rows is None else rows)}
        ports = preset_ports(self.net, used)
        out = []
        for p in PRESETS:
            port = ports[p["key"]]
            gate = _preset_gate(p["key"]) or (PRESET_NO_PORT if port is None else None)
            model = p["model"]
            if model == TURBO_AR and not self.turbo_ar_possible():
                model = "large-v3"           # a cloud or older default worker does not offer it (68b4 A)
            if model == "cohere" and not self.cohere_possible():
                model = "large-v3"           # the Mac or a cloud default worker has no Cohere
            out.append({**p, "model": model, "port": p["port"] if port is None else port,
                        "available": (p["type"], p["engine"]) in self.engines and gate is None, "reason": gate})
        return out

    def overview(self) -> dict:
        rows = self.store.rows()
        return {
            "bind": self.net.bind, "ports": {"from": self.net.port_from, "to": self.net.port_to},
            "published": self.net.published, "peer_visible": self.platform == "linux", "platform": self.platform,
            "warnings": self.warnings(rows), "limits": self.limits.public(),
            "reserved_ports": self.net.reserved_ports, "presets": self.presets(rows),
            "ar_switch": self.store.ar_switch(),       # #68: the one-time Large-v3 -> dialect Turbo switch, or null
            "listeners": [self.public(r) for r in rows],
        }

    # --- self-test (POST /api/wyoming/listeners/{id}/test) ---
    async def self_test(self, lid: str) -> dict:
        """`describe` + one 1 s silence over loopback to the running listener. Silence never reaches a worker
        (the engine's silence gate), so this checks the listener, not the model. Raises LookupError when the
        listener is not listening (the caller answers 409 with the state's reason)."""
        port = self.port_of(lid)
        if port is None:
            raise LookupError(self.state(lid)[1] or "not_listening")
        row = self.store.row(lid)
        if row is not None and row["type"] == "tts":
            return await self._tts_self_test(lid, row, port)
        out = {"info_ok": False, "languages": [], "transcript_ok": False, "latency_ms": None, "error": None}
        writer = None
        try:
            async with asyncio.timeout(TEST_TIMEOUT_SEC):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                await write_event(writer, "describe")
                ev = await read_event(reader)
                asr = (ev.data.get("asr") or [{}]) if ev is not None and ev.type == "info" else None
                if asr:
                    models = asr[0].get("models") or [{}]
                    out["info_ok"] = True
                    out["languages"] = list(models[0].get("languages") or [])
                t0 = time.monotonic()
                fmt = {"rate": 16000, "width": 2, "channels": 1}
                await write_event(writer, "audio-start", fmt)
                await write_event(writer, "audio-chunk", fmt, b"\x00\x00" * 16000)
                await write_event(writer, "audio-stop")
                ev = await read_event(reader)
                out["latency_ms"] = round((time.monotonic() - t0) * 1000)
                if ev is not None and ev.type == "transcript":
                    out["transcript_ok"] = True
                else:
                    out["error"] = (ev.data.get("code") if ev is not None else None) or "no_answer"
        except TimeoutError:
            out["error"] = "timeout"
        except (OSError, FrameError) as e:
            out["error"] = "connect_failed" if not out["info_ok"] else "error"
            log.warning("wyoming listener=%s self-test failed (%s)", lid, type(e).__name__)
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except (OSError, TimeoutError):
                    pass
        return out


    async def _tts_self_test(self, lid: str, row: dict, port: int) -> dict:
        """`describe` + `synthesize` of the fixed sample sentence (tts.SAMPLE, by the listener's language) with its
        own voice, over loopback to its own port. The audio is kept in memory for GET …/test.wav."""
        voice = row["voice"]
        sample = SAMPLE.get(row["language"], SAMPLE["en"])
        engine = self.engine_for(row)
        out = {"kind": "tts", "info_ok": False, "program": None, "voices": [], "voice": voice,
               "parts": len(split_parts(sample, engine.max_part_chars)) if engine is not None else None,
               "audio_sec": None, "gen_ms": None, "first_audio_ms": None, "ok": False, "error": None,
               "audio_url": None}
        writer = None
        try:
            async with asyncio.timeout(tts_test_timeout()):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                await write_event(writer, "describe")
                ev = await read_event(reader)
                tts = (ev.data.get("tts") or []) if ev is not None and ev.type == "info" else []
                if tts:
                    out["info_ok"] = True
                    out["program"] = tts[0].get("name")
                    out["voices"] = [v.get("name") for v in tts[0].get("voices") or []]
                t0 = time.monotonic()
                await write_event(writer, "synthesize", {"text": sample, "voice": {"name": voice}})
                pcm = bytearray()
                while True:
                    ev = await read_event(reader)
                    if ev is None:
                        out["error"] = "no_answer"
                        break
                    if ev.type == "audio-start" and out["first_audio_ms"] is None:
                        out["first_audio_ms"] = round((time.monotonic() - t0) * 1000)
                    elif ev.type == "audio-chunk":
                        pcm += ev.payload
                    elif ev.type == "audio-stop":
                        break
                    elif ev.type == "error":
                        out["error"] = ev.data.get("code") or "error"
                        break
                out["gen_ms"] = round((time.monotonic() - t0) * 1000)
                out["audio_sec"] = audio_sec(len(pcm))
                if out["error"] is None:
                    if pcm:
                        out["ok"] = True
                        self._slots[lid].test_wav = wav_bytes(bytes(pcm))
                        out["audio_url"] = f"/api/wyoming/listeners/{lid}/test.wav"
                    else:
                        out["error"] = "no_audio"
        except TimeoutError:
            out["error"] = "timeout"
        except (OSError, FrameError) as e:
            out["error"] = "connect_failed" if not out["info_ok"] else "error"
            log.warning("wyoming listener=%s self-test failed (%s)", lid, type(e).__name__)
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except (OSError, TimeoutError):
                    pass
        return out


__all__ = ["ListenerStore", "ListenerInvalid", "NetConfig", "Limits", "WyomingManager", "PRESETS", "TTS_CATALOG",
           "preset_ports",
           "parse_port_range", "port_range_is_bad", "default_gateway", "is_loopback_host", "check_allow"]
