"""API keys per client (owner, 8 Nov): every app gets its own revocable key instead of one shared `API_KEY`.

A key is `wak_<8-char id>_<32 random bytes, base64url>`. Only its sha256 is stored (the secret has 256 bits of
entropy, so a fast hash is enough), plus the lookup prefix `wak_<id>`. A key carries scopes:

    v1        /v1 and /openai/v1 (transcription, translation, text translate, TTS, dictation clean-up)
    mcp       /mcp
    lm_proxy  the LM Studio conversation proxy (its own port, lm_proxy.py)
    upload    `POST /api/jobs` and nothing else (#95 iPhone share)

No key opens the rest of `/api` (the console): only the access password does.

Two kinds of *legacy* row keep the keys that existed before this feature working without a change on the
client's side. They are not `wak_` keys, so they are matched by their full hash:

    prefix `legacy-env`      the `API_KEY` env value, scope v1 (seeded on boot; a changed value re-seeds the row)
    prefix `legacy-lmproxy`  the LM Studio proxy's single key (`lm_proxy_key_hash`), scope lm_proxy

The active keys live in memory (a request does no DB I/O) and are reloaded after every write. Usage (last used +
a counter per UTC day) is buffered in memory and written by `flush()` (every 60 s from `Services`, and at
shutdown): one transaction, nothing at all when nothing happened, so the console hears of it (#69 topic
`api_keys`) at most once per flush. Keys, tokens and headers are never logged: key ids and names only.

The "Require a key" switches (`api_require_key_v1`, `api_require_key_mcp`, settings rows) decide whether /v1
(/mcp) needs a valid key; see `required()`.
"""
import asyncio
import hashlib
import json
import hmac
import logging
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone

from .ids import now_iso, ulid

log = logging.getLogger(__name__)

SCOPES = ("v1", "mcp", "lm_proxy", "upload")
KEY_PREFIX = "wak_"
ID_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"
ID_LEN = 8
SECRET_BYTES = 32
KEY_RE = re.compile(r"^wak_[a-z0-9]{8}_[A-Za-z0-9_-]{43}$")
ENV_PREFIX = "legacy-env"
PROXY_PREFIX = "legacy-lmproxy"
ENV_NAME = "Legacy API_KEY (.env)"
PROXY_NAME = "LM Studio proxy (original key)"
MAX_NAME = 64
MAX_KEYS = 50
FLUSH_SEC = 60
KEEP_USAGE_DAYS = 90
REQUIRE_SETTINGS = {"v1": "api_require_key_v1", "mcp": "api_require_key_mcp"}
_DUMMY_HASH = hashlib.sha256(b"whisper-asr-dummy-key").hexdigest()


class ApiKeyError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_key() -> tuple[str, str]:
    """(key, prefix): the key is shown once, the prefix is what the lookup uses."""
    ident = "".join(secrets.choice(ID_CHARS) for _ in range(ID_LEN))
    key = f"{KEY_PREFIX}{ident}_{secrets.token_urlsafe(SECRET_BYTES)}"
    return key, key[:len(KEY_PREFIX) + ID_LEN]


def _day(when: datetime | None = None) -> str:
    return (when or datetime.now(timezone.utc)).strftime("%Y-%m-%d")


def check_name(name) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ApiKeyError(422, "bad_name", "give the key a name")
    name = name.strip()
    if len(name) > MAX_NAME:
        raise ApiKeyError(422, "bad_name", f"the name must be at most {MAX_NAME} characters")
    return name


def check_scopes(scopes) -> list[str]:
    if not isinstance(scopes, list) or not scopes or not all(isinstance(s, str) for s in scopes):
        raise ApiKeyError(422, "bad_scopes", f"scopes must be a non-empty list of {', '.join(SCOPES)}")
    bad = [s for s in scopes if s not in SCOPES]
    if bad:
        raise ApiKeyError(422, "bad_scopes", f"unknown scope; use {', '.join(SCOPES)}")
    return [s for s in SCOPES if s in scopes]          # deduplicated, in the canonical order


class ApiKeys:
    def __init__(self, db, env_api_key: str = "", flush_sec: float = FLUSH_SEC):
        self.db = db
        self.env_api_key = (env_api_key or "").strip()
        self.flush_sec = flush_sec
        self._lock = threading.Lock()
        self._reload_lock = threading.Lock()   # a reload reads and swaps as one step: two writers never leave a stale cache
        self._by_prefix: dict[str, dict] = {}
        self._legacy: list[dict] = []
        self._require: dict[str, bool | None] = {}
        self._pending: dict[tuple[str, str], int] = {}     # (key id, UTC day) -> uses not yet written
        self._last: dict[str, str] = {}                    # key id -> last use (ISO) not yet written
        self.flushes = 0
        self._reload()
        self.seed_env()

    # ---------------------------------------------------------------- cache
    def _reload(self) -> None:
        with self._reload_lock:
            self._reload_locked()

    def _reload_locked(self) -> None:
        rows = self.db.all("SELECT id, name, prefix, key_hash, scopes, legacy FROM api_keys WHERE revoked_at IS NULL")
        by_prefix, legacy = {}, []
        for r in rows:
            entry = {"id": r["id"], "name": r["name"], "prefix": r["prefix"], "hash": r["key_hash"],
                     "legacy": bool(r["legacy"]),
                     "scopes": frozenset(s for s in r["scopes"].split(",") if s)}
            (legacy.append(entry) if entry["legacy"] else by_prefix.__setitem__(r["prefix"], entry))
        require = {}
        for scope, key in REQUIRE_SETTINGS.items():
            v = self.db.get_setting(key)
            require[scope] = v if isinstance(v, bool) else None
        with self._lock:
            self._by_prefix, self._legacy, self._require = by_prefix, legacy, require

    def info(self, key_id) -> dict | None:
        """{id, name, prefix, legacy} of an *active* key from memory (no DB read; never the hash), else None.
        The dictation state and the history's `device` use it."""
        if not key_id:
            return None
        with self._lock:
            entries = [*self._by_prefix.values(), *self._legacy]
        for e in entries:
            if e["id"] == key_id:
                return {"id": e["id"], "name": e["name"], "prefix": e["prefix"], "legacy": e["legacy"]}
        return None

    def has_active(self, scope: str) -> bool:
        with self._lock:
            entries = [*self._by_prefix.values(), *self._legacy]
        return any(scope in e["scopes"] for e in entries)

    # ---------------------------------------------------------------- verify
    def verify(self, token, scope: str) -> dict | None:
        """The key's {id, name} when `token` is an active key with `scope`, else None. Constant-time compares; an
        unknown prefix still costs one dummy compare. A success is counted (in memory)."""
        if not isinstance(token, str) or not token:
            return None
        digest = hash_key(token)
        with self._lock:
            by_prefix, legacy = self._by_prefix, self._legacy
        entry = None
        cand = by_prefix.get(token[:len(KEY_PREFIX) + ID_LEN]) if KEY_RE.match(token) else None
        if cand is not None:
            if hmac.compare_digest(digest, cand["hash"]):
                entry = cand
        else:
            # Not a known `wak_` key: a legacy value (even a `wak_`-shaped one) is matched by its full hash. Every
            # row is compared; the first match that carries the scope wins (two legacy rows may share a hash).
            if not legacy:
                hmac.compare_digest(digest, _DUMMY_HASH)
            for row in legacy:
                if hmac.compare_digest(digest, row["hash"]) and entry is None and scope in row["scopes"]:
                    entry = row
        if entry is None or scope not in entry["scopes"]:
            return None
        self._touch(entry["id"])
        return {"id": entry["id"], "name": entry["name"]}

    def _touch(self, key_id: str) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            slot = (key_id, _day(now))
            self._pending[slot] = self._pending.get(slot, 0) + 1
            self._last[key_id] = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # ---------------------------------------------------------------- the "require" switches
    def required(self, scope: str) -> bool:
        """Does `scope` need a valid key (or the access password)? An explicitly stored switch wins; otherwise v1
        follows the `API_KEY` env (set = on, as it always was) and mcp is off."""
        with self._lock:
            stored = self._require.get(scope)
        if stored is not None:
            return stored
        return bool(self.env_api_key) if scope == "v1" else False

    def require_state(self) -> dict:
        with self._lock:
            stored = dict(self._require)
        out = {}
        for scope in REQUIRE_SETTINGS:
            if stored.get(scope) is not None:
                out[scope] = {"on": stored[scope], "source": "setting"}
            elif scope == "v1" and self.env_api_key:
                out[scope] = {"on": True, "source": "env"}
            else:
                out[scope] = {"on": False, "source": "default"}
        return out

    def env_gated(self, scope: str) -> bool:
        """`/v1` is gated only because `API_KEY` is set (no stored switch): today's rule, which has no loopback
        exemption without an access password. An explicit switch (either way) is the new, loopback-trusting rule."""
        return self.require_state()[scope]["source"] == "env"

    def set_required(self, scope: str, on: bool) -> None:
        if scope not in REQUIRE_SETTINGS or not isinstance(on, bool):
            raise ApiKeyError(422, "bad_value", "the switch must be true or false")
        self.db.set_setting(REQUIRE_SETTINGS[scope], on)
        self._reload()
        log.info("api keys: require key on %s set to %s", scope, "on" if on else "off")

    # ---------------------------------------------------------------- legacy rows
    def seed_env(self) -> None:
        """A non-empty `API_KEY` becomes a legacy row (scope v1) once; a changed value re-seeds it (and lifts a
        revoke, the new value being a new key). An emptied value leaves the row alone: revoke it on the card."""
        if self.env_api_key:
            self.upsert_legacy(ENV_PREFIX, ENV_NAME, ["v1"], hash_key(self.env_api_key), now_iso())

    def upsert_legacy(self, prefix: str, name: str, scopes: list[str], key_hash: str, created_at: str) -> None:
        row = self.db.one("SELECT id, key_hash FROM api_keys WHERE prefix=?", (prefix,))
        if row is None:
            kid = ulid()
            self.db.execute("INSERT INTO api_keys(id, name, prefix, key_hash, scopes, created_at, legacy)"
                            " VALUES(?,?,?,?,?,?,1)", (kid, name, prefix, key_hash, ",".join(scopes), created_at))
            log.info("api keys: legacy key seeded id=%s name=%s", kid, name)
        elif row["key_hash"] != key_hash:
            self.db.execute("UPDATE api_keys SET key_hash=?, created_at=?, revoked_at=NULL, last_used_at=NULL"
                            " WHERE id=?", (key_hash, created_at, row["id"]))
            log.info("api keys: legacy key replaced id=%s", row["id"])
        else:
            return
        self._reload()

    # ---------------------------------------------------------------- writes
    def _get(self, key_id: str):
        row = self.db.one("SELECT * FROM api_keys WHERE id=?", (key_id,))
        if row is None:
            raise ApiKeyError(404, "not_found", "no such key")
        return row

    def create(self, name, scopes, paired: dict | None = None) -> tuple[dict, str]:
        """A new key. `paired` = {device, client} marks a key made by a dictation pairing code (item 6)."""
        name, scopes = check_name(name), check_scopes(scopes)
        with self.db.locked():
            if self.db.one("SELECT COUNT(*) AS n FROM api_keys")["n"] >= MAX_KEYS:
                raise ApiKeyError(409, "too_many_keys",
                                  f"at most {MAX_KEYS} keys; delete revoked ones to make room")
            key, prefix = new_key()
            kid = ulid()
            self.db.execute("INSERT INTO api_keys(id, name, prefix, key_hash, scopes, created_at, legacy, paired)"
                            " VALUES(?,?,?,?,?,?,0,?)",
                            (kid, name, prefix, hash_key(key), ",".join(scopes), now_iso(),
                             json.dumps(paired, ensure_ascii=False) if paired else None))
        self._reload()
        log.info("api keys: created id=%s name=%s scopes=%s", kid, name, ",".join(scopes))
        return self.get(kid), key

    def rotate(self, key_id: str) -> tuple[dict, str]:
        with self.db.locked():
            row = self._get(key_id)
            if row["legacy"]:
                raise ApiKeyError(409, "legacy_key", "this key came from before API keys; create a new key and "
                                                     "revoke this one")
            if row["revoked_at"]:
                raise ApiKeyError(409, "revoked", "a revoked key cannot be rotated; create a new key")
            key, prefix = new_key()
            self.db.execute("UPDATE api_keys SET prefix=?, key_hash=?, created_at=?, last_used_at=NULL WHERE id=?",
                            (prefix, hash_key(key), now_iso(), key_id))
        with self._lock:
            self._last.pop(key_id, None)
        self._reload()
        log.info("api keys: rotated id=%s name=%s", key_id, row["name"])
        return self.get(key_id), key

    def update(self, key_id: str, name=None, scopes=None) -> dict:
        row = self._get(key_id)
        sets, params = [], []
        if name is not None:
            sets.append("name=?")
            params.append(check_name(name))
        if scopes is not None:
            scopes = check_scopes(scopes)
            if row["legacy"] and ",".join(scopes) != row["scopes"]:
                raise ApiKeyError(409, "legacy_key", "the scopes of a key from before API keys cannot change")
            sets.append("scopes=?")
            params.append(",".join(scopes))
        if not sets:
            raise ApiKeyError(422, "empty_patch", "send a name or scopes")
        self.db.execute(f"UPDATE api_keys SET {', '.join(sets)} WHERE id=?", (*params, key_id))
        self._reload()
        log.info("api keys: updated id=%s", key_id)
        return self.get(key_id)

    def revoke(self, key_id: str) -> dict:
        row = self._get(key_id)
        if not row["revoked_at"]:
            self.db.execute("UPDATE api_keys SET revoked_at=? WHERE id=?", (now_iso(), key_id))
            self._reload()
            log.info("api keys: revoked id=%s name=%s", key_id, row["name"])
        return self.get(key_id)

    def unpair(self, key_id) -> dict:
        """Self-unpair (DELETE /v1/dictate/pair): revoke the key that made the call. A legacy key is not a device."""
        info = self.info(key_id)
        if info is None or info["legacy"]:
            raise ApiKeyError(409, "not_a_key", "only a device key (wak_…) can unpair itself")
        return self.revoke(key_id)

    def purge(self, key_id: str) -> None:
        row = self._get(key_id)
        if not row["revoked_at"]:
            raise ApiKeyError(409, "not_revoked", "revoke the key before deleting it")
        if row["legacy"]:
            raise ApiKeyError(409, "legacy_key", "a key from before API keys stays listed (it would be seeded "
                                                 "again from the old setting)")
        self.db.transaction([("DELETE FROM api_key_usage WHERE key_id=?", (key_id,)),
                             ("DELETE FROM api_keys WHERE id=?", (key_id,))])
        with self._lock:
            self._last.pop(key_id, None)
            for slot in [s for s in self._pending if s[0] == key_id]:
                self._pending.pop(slot)
        log.info("api keys: deleted id=%s name=%s", key_id, row["name"])

    # ---------------------------------------------------------------- reads
    def _usage(self) -> dict[str, tuple[int, int]]:
        today = datetime.now(timezone.utc)
        d0, d6 = _day(today), _day(today - timedelta(days=6))
        out = {r["key_id"]: (r["d1"] or 0, r["d7"] or 0) for r in self.db.all(
            "SELECT key_id, SUM(CASE WHEN day=? THEN count ELSE 0 END) AS d1, SUM(count) AS d7"
            " FROM api_key_usage WHERE day>=? GROUP BY key_id", (d0, d6))}
        with self._lock:
            pending = dict(self._pending)
        for (kid, day), n in pending.items():
            if day >= d6:
                d1, d7 = out.get(kid, (0, 0))
                out[kid] = (d1 + (n if day == d0 else 0), d7 + n)
        return out

    @staticmethod
    def _paired(raw) -> dict | None:
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        return {"device": data.get("device"), "client": data.get("client")}

    def _public(self, r, usage: dict, last: dict) -> dict:
        d1, d7 = usage.get(r["id"], (0, 0))
        return {"id": r["id"], "name": r["name"], "prefix": r["prefix"], "scopes": [s for s in r["scopes"].split(",") if s],
                "created_at": r["created_at"], "last_used_at": last.get(r["id"]) or r["last_used_at"],
                "revoked_at": r["revoked_at"], "legacy": bool(r["legacy"]), "uses_24h": d1, "uses_7d": d7,
                "paired": self._paired(r["paired"])}

    def list(self) -> list[dict]:
        rows = self.db.all("SELECT * FROM api_keys ORDER BY created_at, id")
        usage = self._usage()
        with self._lock:
            last = dict(self._last)
        return [self._public(r, usage, last) for r in rows]

    def get(self, key_id: str) -> dict:
        row = self._get(key_id)
        with self._lock:
            last = dict(self._last)
        return self._public(row, self._usage(), last)

    # ---------------------------------------------------------------- usage buffer
    def flush(self) -> int:
        """Write the buffered usage in one transaction; returns how many keys it touched (0 = nothing to write)."""
        with self._lock:
            pending, last = self._pending, self._last
            self._pending, self._last = {}, {}
        if not pending and not last:
            return 0
        # A use older than the key's (re)creation is dropped (a rotate raced this flush); a use of a key that was
        # deleted meanwhile writes nothing (no orphan usage rows).
        stmts = [("UPDATE api_keys SET last_used_at=? WHERE id=? AND created_at<=?", (ts, kid, ts))
                 for kid, ts in last.items()]
        stmts += [("INSERT INTO api_key_usage(key_id, day, count) SELECT ?, ?, ? FROM api_keys WHERE id=?"
                   " ON CONFLICT(key_id, day) DO UPDATE SET count=count+excluded.count", (kid, day, n, kid))
                  for (kid, day), n in pending.items()]
        try:
            self.db.transaction(stmts)
        except Exception:
            with self._lock:                                  # keep the counts for the next flush
                for slot, n in pending.items():
                    self._pending[slot] = self._pending.get(slot, 0) + n
                for kid, ts in last.items():
                    self._last.setdefault(kid, ts)
            raise
        self.flushes += 1
        return len({kid for kid, _ in pending} | set(last))

    def prune(self) -> None:
        cutoff = _day(datetime.now(timezone.utc) - timedelta(days=KEEP_USAGE_DAYS))
        self.db.execute("DELETE FROM api_key_usage WHERE day<?", (cutoff,))

    async def run_forever(self) -> None:
        try:
            await asyncio.to_thread(self.prune)
        except Exception as e:                               # noqa: BLE001 - housekeeping never stops the app
            log.warning("api keys: usage prune failed (%s)", type(e).__name__)
        while True:
            await asyncio.sleep(self.flush_sec)
            try:
                await asyncio.to_thread(self.flush)
            except Exception as e:                           # noqa: BLE001
                log.warning("api keys: usage flush failed (%s)", type(e).__name__)
